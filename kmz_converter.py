
import zipfile
import xml.etree.ElementTree as ET
import re
from pyproj import Transformer
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment


def convert_to_state_plane(latitude, longitude):
    """Convert WGS84 coordinates to Texas State Plane Zone 4203 (Central) in feet"""
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:2277", always_xy=True)
    easting, northing = transformer.transform(longitude, latitude)
    return northing, easting


def extract_coordinates_from_kmz(kmz_file_path):
    """Extract placemark coordinates from a KMZ file and convert to State Plane coordinates
    
    Args:
        kmz_file_path: Path to the KMZ file (string or file-like object)
        
    Returns:
        List of dictionaries containing placemark data with keys:
        - Placemark_ID: The identifier (e.g., "B-12", "ERT-5")
        - Latitude: WGS84 latitude
        - Longitude: WGS84 longitude
        - Northing: Texas State Plane northing in feet
        - Easting: Texas State Plane easting in feet
    """
    coordinates = []

    with zipfile.ZipFile(kmz_file_path, 'r') as kmz:
        kml_files = [f for f in kmz.namelist() if f.endswith('.kml')]

        if not kml_files:
            return coordinates

        with kmz.open(kml_files[0]) as kml_file:
            kml_content = kml_file.read().decode('utf-8')

    root = ET.fromstring(kml_content)
    namespace = {'kml': 'http://www.opengis.net/kml/2.2'}
    placemarks = root.findall('.//kml:Placemark', namespace)
    pattern = re.compile(r'^([A-Z]+)-(\d+)$', re.IGNORECASE)

    for placemark in placemarks:
        name_elem = placemark.find('.//kml:name', namespace)
        name = name_elem.text if name_elem is not None else "Unnamed"

        match = pattern.match(name.strip())
        if match:
            point = placemark.find('.//kml:Point/kml:coordinates', namespace)
            if point is not None:
                coords_text = point.text.strip()
                if coords_text:
                    coord_parts = coords_text.split(',')
                    if len(coord_parts) >= 2:
                        longitude = float(coord_parts[0])
                        latitude = float(coord_parts[1])

                        prefix = match.group(1).upper()
                        number = match.group(2)
                        identifier = f"{prefix}-{number}"

                        northing, easting = convert_to_state_plane(latitude, longitude)

                        coordinates.append({
                            'Placemark_ID': identifier,
                            'Latitude': latitude,
                            'Longitude': longitude,
                            'Northing': round(northing, 2),
                            'Easting': round(easting, 2)
                        })

    return coordinates


def save_to_excel(coordinates, output_file):
    """Save coordinates to a formatted Excel file
    
    Args:
        coordinates: List of coordinate dictionaries from extract_coordinates_from_kmz()
        output_file: Path where the Excel file should be saved
        
    Returns:
        True if successful, False if no coordinates to save
    """
    import os
    
    if not coordinates:
        return False

    grouped_data = {}
    for coord in coordinates:
        prefix = coord['Placemark_ID'].split('-')[0]
        if prefix not in grouped_data:
            grouped_data[prefix] = []
        grouped_data[prefix].append(coord)

    if os.path.exists(output_file):
        os.remove(output_file)

    wb = Workbook()
    wb.remove(wb.active)

    header_font = Font(name="Segoe UI", bold=True, color="FFFFFF")
    data_font = Font(name="Segoe UI")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    light_blue_fill = PatternFill(start_color="D9E2F3", end_color="D9E2F3", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    center_alignment = Alignment(horizontal='center', vertical='center')
    border = Border(
        left=Side(border_style="thin", color="4472C4"),
        right=Side(border_style="thin", color="4472C4"),
        top=Side(border_style="thin", color="4472C4"),
        bottom=Side(border_style="thin", color="4472C4")
    )

    for prefix, data in sorted(grouped_data.items()):
        sheet_name = f"{prefix}_Points"
        if len(sheet_name) > 31:
            sheet_name = sheet_name[:31]

        ws = wb.create_sheet(title=sheet_name)

        headers = ['Placemark_ID', 'Latitude', 'Longitude', 'Northing', 'Easting']
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=2, column=col, value=header)
            cell.font = Font(name="Segoe UI", bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.border = border
            cell.alignment = Alignment(horizontal='center', vertical='center')

        cell = ws.cell(row=1, column=1, value="")
        cell.font = Font(name="Segoe UI", bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.border = border

        ws.merge_cells('B1:C1')
        cell = ws.cell(row=1, column=2, value="WGS 84")
        cell.font = Font(name="Segoe UI", bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.border = border
        cell.alignment = Alignment(horizontal='center', vertical='center')

        ws.merge_cells('D1:E1')
        cell = ws.cell(row=1, column=4, value="State Plane TX Central Zone (Feet)")
        cell.font = Font(name="Segoe UI", bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.border = border
        cell.alignment = Alignment(horizontal='center', vertical='center')

        sorted_data = sorted(data, key=lambda x: (
            x['Placemark_ID'].split('-')[0],
            int(x['Placemark_ID'].split('-')[1])
        ))

        for row_idx, coord in enumerate(sorted_data, 3):
            fill = light_blue_fill if row_idx % 2 == 1 else white_fill

            cell = ws.cell(row=row_idx, column=1, value=coord['Placemark_ID'])
            cell.font = data_font
            cell.fill = fill
            cell.border = border
            cell.alignment = center_alignment

            cell = ws.cell(row=row_idx, column=2, value=coord['Latitude'])
            cell.font = data_font
            cell.fill = fill
            cell.border = border
            cell.alignment = center_alignment

            cell = ws.cell(row=row_idx, column=3, value=coord['Longitude'])
            cell.font = data_font
            cell.fill = fill
            cell.border = border
            cell.alignment = center_alignment

            cell = ws.cell(row=row_idx, column=4, value=coord['Northing'])
            cell.font = data_font
            cell.fill = fill
            cell.border = border
            cell.alignment = center_alignment

            cell = ws.cell(row=row_idx, column=5, value=coord['Easting'])
            cell.font = data_font
            cell.fill = fill
            cell.border = border
            cell.alignment = center_alignment

        for col in range(1, 6):
            max_length = 0
            column_letter = ws.cell(row=1, column=col).column_letter
            for row in ws.iter_rows(min_col=col, max_col=col):
                for cell in row:
                    if cell.value:
                        max_length = max(max_length, len(str(cell.value)))
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column_letter].width = adjusted_width

    wb.save(output_file)
    return True


def process_kmz_to_excel(kmz_file_path, output_file='placemark_coordinates.xlsx'):
    """Complete workflow: Extract coordinates from KMZ and save to Excel
    
    Args:
        kmz_file_path: Path to the input KMZ file
        output_file: Path for the output Excel file (default: 'placemark_coordinates.xlsx')
        
    Returns:
        Dictionary with:
        - success: Boolean indicating if processing succeeded
        - coordinates: List of extracted coordinates (empty if failed)
        - output_file: Path to the created Excel file (None if failed)
        - message: Status message
    """
    coordinates = extract_coordinates_from_kmz(kmz_file_path)
    
    if not coordinates:
        return {
            'success': False,
            'coordinates': [],
            'output_file': None,
            'message': 'No matching placemarks found in KMZ file'
        }
    
    success = save_to_excel(coordinates, output_file)
    
    if success:
        return {
            'success': True,
            'coordinates': coordinates,
            'output_file': output_file,
            'message': f'Successfully processed {len(coordinates)} placemarks'
        }
    else:
        return {
            'success': False,
            'coordinates': coordinates,
            'output_file': None,
            'message': 'Failed to save Excel file'
        }
