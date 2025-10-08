import streamlit as st
import pandas as pd
import folium
from streamlit_folium import st_folium
import numpy as np
import math
import io
import tempfile
import os
from datetime import datetime
import plotly.express as px
import plotly.graph_objects as go

# Page configuration
st.set_page_config(
    page_title="Geotechnical Site Analysis Tool",
    page_icon="🗺️",
    layout="wide"
)

st.title("🗺️ Geotechnical Site Analysis Tool")
st.markdown("Upload your geotechnical data files to generate an interactive map with proximity analysis")

# Import KMZ converter functions
from kmz_converter import extract_coordinates_from_kmz, process_kmz_to_excel
import zipfile
import xml.etree.ElementTree as ET
from scipy.spatial import ConvexHull
from sklearn.cluster import DBSCAN
from shapely.geometry import Point, Polygon as ShapelyPolygon, MultiPolygon
from shapely.ops import unary_union
from scipy.spatial import Delaunay, Voronoi, voronoi_plot_2d
import alphashape
from scipy.spatial.distance import cdist

# Sidebar for file uploads
st.sidebar.header("📁 Upload Data Files")

# Coordinate input method selection
coord_input_method = st.sidebar.radio(
    "Choose coordinate input method:",
    ["Excel File", "KMZ File"],
    help="Select whether to upload coordinates as Excel or extract from KMZ file"
)

# File upload widgets based on selection
if coord_input_method == "Excel File":
    coords_file = st.sidebar.file_uploader(
        "Coordinates Excel File (with PLT_Points and TP_Points sheets)",
        type=['xlsx', 'xlsm'],
        help="Excel file containing boring coordinates and PLT/TP point sheets"
    )
    kmz_file = None
else:
    coords_file = None
    kmz_file = st.sidebar.file_uploader(
        "KMZ File (with PLT, TP, and Boring placemarks)",
        type=['kmz'],
        help="KMZ file containing placemark coordinates for borings, PLTs, and test pits"
    )

borings_file = st.sidebar.file_uploader(
    "Boring Logs CSV File",
    type=['csv'],
    help="CSV file containing boring log data"
)

plt_data_file = st.sidebar.file_uploader(
    "PLT Test Data Excel File",
    type=['xlsx', 'xlsm'],
    help="Excel file containing PLT test results"
)

# Optional boundary file for zone clipping
boundary_kmz_file = st.sidebar.file_uploader(
    "Project Boundary KMZ (Optional)",
    type=['kmz'],
    help="KMZ file containing project boundary polygon for zone clipping"
)

# Configuration options
st.sidebar.header("⚙️ Analysis Settings")
proximity_distance = st.sidebar.slider(
    "Proximity Analysis Distance (feet)",
    min_value=50,
    max_value=500,
    value=100,
    step=25,
    help="Maximum distance to consider for proximity analysis"
)

# Function to calculate distance between two points using Haversine formula
@st.cache_data
def calculate_distance_feet(lat1, lon1, lat2, lon2):
    """Calculate distance between two points in feet using Haversine formula"""
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a))
    
    r = 6371000  # Radius of earth in meters
    distance_meters = c * r
    distance_feet = distance_meters * 3.28084
    return distance_feet

def create_excel_report(plt_proximity_results, df, plt_clean, tp_clean, proximity_distance, plt_test_data):
    """Create a comprehensive Excel report matching the existing format with lateral data"""
    
    # Create a BytesIO buffer to store the Excel file
    buffer = io.BytesIO()
    
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        
        # Sheet 1: Boring-PLT Proximity (matching existing format)
        boring_plt_data = []
        
        for result in plt_proximity_results:
            if result['Nearby_Borings']:  # Only include PLTs with nearby borings
                plt_row = plt_clean[plt_clean['Pile ID'] == result['PLT_ID']].iloc[0]
                plt_lat = plt_row["WGS 84"]
                plt_lon = plt_row["Unnamed: 2"]
                
                # Get PLT test data for this PLT
                plt_test_matches = plt_test_data[plt_test_data['Pile ID'].str.startswith(str(result['PLT_ID']), na=False)]
                
                # Initialize PLT test values
                plt_data_a = {'Max_Vertical_Load_A': None, 'Max_Vertical_Displacement_A': None, 
                             'Max_Compression_Load_A': None, 'Max_Compression_Displacement_A': None,
                             'Max_Lateral_Load_G1_A': None, 'Max_Lateral_Displacement_G1_A': None,
                             'Max_Lateral_Load_G2_A': None, 'Max_Lateral_Displacement_G2_A': None}
                plt_data_b = {'Max_Vertical_Load_B': None, 'Max_Vertical_Displacement_B': None,
                             'Max_Compression_Load_B': None, 'Max_Compression_Displacement_B': None,
                             'Max_Lateral_Load_G1_B': None, 'Max_Lateral_Displacement_G1_B': None,
                             'Max_Lateral_Load_G2_B': None, 'Max_Lateral_Displacement_G2_B': None}
                
                # Extract PLT test data
                for _, test_data in plt_test_matches.iterrows():
                    test_id = test_data['Pile ID']
                    if pd.isna(test_id) or test_id == 'Pile ID':
                        continue
                    
                    # Determine if this is A or B variant
                    is_a_variant = str(test_id).endswith('A')
                    target_dict = plt_data_a if is_a_variant else plt_data_b
                    suffix = '_A' if is_a_variant else '_B'
                    
                    # Extract values with error handling
                    try:
                        target_dict[f'Max_Vertical_Load{suffix}'] = float(test_data.get('Max. Vertical Load (lb)', 0)) if pd.notna(test_data.get('Max. Vertical Load (lb)')) else None
                        target_dict[f'Max_Vertical_Displacement{suffix}'] = float(test_data.get(' Max. Vertical Displacement (in)', 0)) if pd.notna(test_data.get(' Max. Vertical Displacement (in)')) else None
                        target_dict[f'Max_Compression_Load{suffix}'] = float(test_data.get('Max. Compression Load (lb)', 0)) if pd.notna(test_data.get('Max. Compression Load (lb)')) else None
                        target_dict[f'Max_Compression_Displacement{suffix}'] = float(test_data.get('Max. Compression Displacement (in.)', 0)) if pd.notna(test_data.get('Max. Compression Displacement (in.)')) else None
                        
                        # Lateral data from column positions
                        try:
                            lateral_g1_load = test_data.iloc[8] if len(test_data) > 8 else None
                            lateral_g1_disp = test_data.iloc[9] if len(test_data) > 9 else None
                            lateral_g2_load = test_data.iloc[11] if len(test_data) > 11 else None
                            lateral_g2_disp = test_data.iloc[12] if len(test_data) > 12 else None
                            
                            target_dict[f'Max_Lateral_Load_G1{suffix}'] = float(lateral_g1_load) if pd.notna(lateral_g1_load) and str(lateral_g1_load) != 'nan' else None
                            target_dict[f'Max_Lateral_Displacement_G1{suffix}'] = float(lateral_g1_disp) if pd.notna(lateral_g1_disp) and str(lateral_g1_disp) != 'nan' else None
                            target_dict[f'Max_Lateral_Load_G2{suffix}'] = float(lateral_g2_load) if pd.notna(lateral_g2_load) and str(lateral_g2_load) != 'nan' else None
                            target_dict[f'Max_Lateral_Displacement_G2{suffix}'] = float(lateral_g2_disp) if pd.notna(lateral_g2_disp) and str(lateral_g2_disp) != 'nan' else None
                        except (IndexError, ValueError, TypeError):
                            pass
                    except (ValueError, TypeError):
                        pass
                
                # Create rows for each nearby boring
                for boring_id, distance in result['Nearby_Borings']:
                    boring_data = df[df['Boring No.'] == boring_id]
                    if boring_data.empty:
                        continue
                    
                    boring_info = boring_data.iloc[0]
                    boring_lat = boring_info["WGS 84"]
                    boring_lon = boring_info["Unnamed: 2"]
                    
                    # Calculate boring statistics
                    boring_layers = len(boring_data)
                    boring_depths = boring_data['Bottom of Layer'].max() if 'Bottom of Layer' in boring_data.columns else None
                    primary_soil = boring_data['USCS_Name'].mode().iloc[0] if 'USCS_Name' in boring_data.columns and not boring_data['USCS_Name'].empty else 'Unknown'
                    
                    # Calculate average N values for depth ranges
                    avg_n_0_5 = None
                    avg_n_5_10 = None
                    avg_moisture = None
                    
                    if 'N' in boring_data.columns and 'Top of Layer' in boring_data.columns and 'Bottom of Layer' in boring_data.columns:
                        # 0-5 ft range
                        shallow_layers = boring_data[(boring_data['Top of Layer'] < 5) & (boring_data['Bottom of Layer'] > 0)]
                        if not shallow_layers.empty and shallow_layers['N'].notna().any():
                            try:
                                # Convert to numeric, errors='coerce' will turn invalid values to NaN
                                n_values = pd.to_numeric(shallow_layers['N'], errors='coerce')
                                avg_n_0_5 = n_values.mean() if not n_values.isna().all() else None
                            except:
                                avg_n_0_5 = None
                        
                        # 5-10 ft range  
                        mid_layers = boring_data[(boring_data['Top of Layer'] < 10) & (boring_data['Bottom of Layer'] > 5)]
                        if not mid_layers.empty and mid_layers['N'].notna().any():
                            try:
                                n_values = pd.to_numeric(mid_layers['N'], errors='coerce')
                                avg_n_5_10 = n_values.mean() if not n_values.isna().all() else None
                            except:
                                avg_n_5_10 = None
                    
                    if 'Moisture_Content' in boring_data.columns:
                        try:
                            moisture_values = pd.to_numeric(boring_data['Moisture_Content'], errors='coerce').dropna()
                            if not moisture_values.empty:
                                avg_moisture = moisture_values.mean()
                        except:
                            avg_moisture = None
                    
                    row_data = {
                        'Boring_ID': boring_id,
                        'PLT_ID': result['PLT_ID'],
                        'Distance_Feet': round(distance, 1),
                        'Boring_Coordinates': f"{boring_lat:.6f}, {boring_lon:.6f}",
                        'PLT_Coordinates': f"{plt_lat:.6f}, {plt_lon:.6f}",
                        'Boring_Total_Depth': boring_depths,
                        'Boring_Layers_Count': boring_layers,
                        'Boring_Primary_Soil': primary_soil,
                        'Boring_Avg_N_0_5ft': avg_n_0_5,
                        'Boring_Avg_N_5_10ft': avg_n_5_10,
                        'Boring_Avg_Moisture': avg_moisture,
                        **plt_data_a,
                        **plt_data_b
                    }
                    
                    boring_plt_data.append(row_data)
        
        # Always create the Boring-PLT Proximity sheet, even if empty
        if boring_plt_data:
            boring_plt_df = pd.DataFrame(boring_plt_data)
        else:
            # Create empty dataframe with expected columns
            boring_plt_df = pd.DataFrame(columns=[
                'Boring_ID', 'PLT_ID', 'Distance_Feet', 'Boring_Coordinates', 'PLT_Coordinates',
                'Boring_Total_Depth', 'Boring_Layers_Count', 'Boring_Primary_Soil',
                'Boring_Avg_N_0_5ft', 'Boring_Avg_N_5_10ft', 'Boring_Avg_Moisture',
                'Max_Vertical_Load_A', 'Max_Vertical_Displacement_A', 'Max_Compression_Load_A', 'Max_Compression_Displacement_A',
                'Max_Lateral_Load_G1_A', 'Max_Lateral_Displacement_G1_A', 'Max_Lateral_Load_G2_A', 'Max_Lateral_Displacement_G2_A',
                'Max_Vertical_Load_B', 'Max_Vertical_Displacement_B', 'Max_Compression_Load_B', 'Max_Compression_Displacement_B',
                'Max_Lateral_Load_G1_B', 'Max_Lateral_Displacement_G1_B', 'Max_Lateral_Load_G2_B', 'Max_Lateral_Displacement_G2_B'
            ])
        boring_plt_df.to_excel(writer, sheet_name='Boring-PLT Proximity', index=False)
        
        # Sheet 2: TestPit-PLT Proximity (similar format for test pits)
        testpit_plt_data = []
        
        for result in plt_proximity_results:
            if result['Nearby_Test_Pits']:  # Only include PLTs with nearby test pits
                plt_row = plt_clean[plt_clean['Pile ID'] == result['PLT_ID']].iloc[0]
                plt_lat = plt_row["WGS 84"]
                plt_lon = plt_row["Unnamed: 2"]
                
                # Get PLT test data (same as above)
                plt_test_matches = plt_test_data[plt_test_data['Pile ID'].str.startswith(str(result['PLT_ID']), na=False)]
                
                plt_data_a = {'Max_Vertical_Load_A': None, 'Max_Vertical_Displacement_A': None, 
                             'Max_Compression_Load_A': None, 'Max_Compression_Displacement_A': None,
                             'Max_Lateral_Load_G1_A': None, 'Max_Lateral_Displacement_G1_A': None,
                             'Max_Lateral_Load_G2_A': None, 'Max_Lateral_Displacement_G2_A': None}
                plt_data_b = {'Max_Vertical_Load_B': None, 'Max_Vertical_Displacement_B': None,
                             'Max_Compression_Load_B': None, 'Max_Compression_Displacement_B': None,
                             'Max_Lateral_Load_G1_B': None, 'Max_Lateral_Displacement_G1_B': None,
                             'Max_Lateral_Load_G2_B': None, 'Max_Lateral_Displacement_G2_B': None}
                
                # Extract PLT test data (same logic as above)
                for _, test_data in plt_test_matches.iterrows():
                    test_id = test_data['Pile ID']
                    if pd.isna(test_id) or test_id == 'Pile ID':
                        continue
                    
                    is_a_variant = str(test_id).endswith('A')
                    target_dict = plt_data_a if is_a_variant else plt_data_b
                    suffix = '_A' if is_a_variant else '_B'
                    
                    try:
                        target_dict[f'Max_Vertical_Load{suffix}'] = float(test_data.get('Max. Vertical Load (lb)', 0)) if pd.notna(test_data.get('Max. Vertical Load (lb)')) else None
                        target_dict[f'Max_Vertical_Displacement{suffix}'] = float(test_data.get(' Max. Vertical Displacement (in)', 0)) if pd.notna(test_data.get(' Max. Vertical Displacement (in)')) else None
                        target_dict[f'Max_Compression_Load{suffix}'] = float(test_data.get('Max. Compression Load (lb)', 0)) if pd.notna(test_data.get('Max. Compression Load (lb)')) else None
                        target_dict[f'Max_Compression_Displacement{suffix}'] = float(test_data.get('Max. Compression Displacement (in.)', 0)) if pd.notna(test_data.get('Max. Compression Displacement (in.)')) else None
                        
                        # Lateral data
                        try:
                            lateral_g1_load = test_data.iloc[8] if len(test_data) > 8 else None
                            lateral_g1_disp = test_data.iloc[9] if len(test_data) > 9 else None
                            lateral_g2_load = test_data.iloc[11] if len(test_data) > 11 else None
                            lateral_g2_disp = test_data.iloc[12] if len(test_data) > 12 else None
                            
                            target_dict[f'Max_Lateral_Load_G1{suffix}'] = float(lateral_g1_load) if pd.notna(lateral_g1_load) and str(lateral_g1_load) != 'nan' else None
                            target_dict[f'Max_Lateral_Displacement_G1{suffix}'] = float(lateral_g1_disp) if pd.notna(lateral_g1_disp) and str(lateral_g1_disp) != 'nan' else None
                            target_dict[f'Max_Lateral_Load_G2{suffix}'] = float(lateral_g2_load) if pd.notna(lateral_g2_load) and str(lateral_g2_load) != 'nan' else None
                            target_dict[f'Max_Lateral_Displacement_G2{suffix}'] = float(lateral_g2_disp) if pd.notna(lateral_g2_disp) and str(lateral_g2_disp) != 'nan' else None
                        except (IndexError, ValueError, TypeError):
                            pass
                    except (ValueError, TypeError):
                        pass
                
                # Create rows for each nearby test pit
                for tp_id, distance in result['Nearby_Test_Pits']:
                    tp_row = tp_clean[tp_clean['Test Pit No.'] == tp_id].iloc[0]
                    tp_lat = tp_row["WGS 84"]
                    tp_lon = tp_row["Unnamed: 2"]
                    
                    row_data = {
                        'TestPit_ID': tp_id,
                        'PLT_ID': result['PLT_ID'],
                        'Distance_Feet': round(distance, 1),
                        'TestPit_Coordinates': f"{tp_lat:.6f}, {tp_lon:.6f}",
                        'PLT_Coordinates': f"{plt_lat:.6f}, {plt_lon:.6f}",
                        **plt_data_a,
                        **plt_data_b
                    }
                    
                    testpit_plt_data.append(row_data)
        
        # Always create the TestPit-PLT Proximity sheet, even if empty
        if testpit_plt_data:
            testpit_plt_df = pd.DataFrame(testpit_plt_data)
        else:
            # Create empty dataframe with expected columns
            testpit_plt_df = pd.DataFrame(columns=[
                'TestPit_ID', 'PLT_ID', 'Distance_Feet', 'TestPit_Coordinates', 'PLT_Coordinates',
                'Max_Vertical_Load_A', 'Max_Vertical_Displacement_A', 'Max_Compression_Load_A', 'Max_Compression_Displacement_A',
                'Max_Lateral_Load_G1_A', 'Max_Lateral_Displacement_G1_A', 'Max_Lateral_Load_G2_A', 'Max_Lateral_Displacement_G2_A',
                'Max_Vertical_Load_B', 'Max_Vertical_Displacement_B', 'Max_Compression_Load_B', 'Max_Compression_Displacement_B',
                'Max_Lateral_Load_G1_B', 'Max_Lateral_Displacement_G1_B', 'Max_Lateral_Load_G2_B', 'Max_Lateral_Displacement_G2_B'
            ])
        testpit_plt_df.to_excel(writer, sheet_name='TestPit-PLT Proximity', index=False)
        
        # Sheet 3: Summary Report
        summary_data = []
        covered_plts = [r for r in plt_proximity_results if r['Has_Nearby_Investigation']]
        uncovered_plts = [r for r in plt_proximity_results if not r['Has_Nearby_Investigation']]
        
        summary_data.append(['Analysis Parameter', 'Value'])
        summary_data.append(['Analysis Date', datetime.now().strftime('%Y-%m-%d %H:%M:%S')])
        summary_data.append(['Proximity Distance (ft)', proximity_distance])
        summary_data.append(['Total PLTs Analyzed', len(plt_proximity_results)])
        summary_data.append(['PLTs with Nearby Investigations', len(covered_plts)])
        summary_data.append(['PLTs without Nearby Investigations', len(uncovered_plts)])
        summary_data.append(['Coverage Percentage', f"{(len(covered_plts)/len(plt_proximity_results)*100):.1f}%"])
        summary_data.append(['Total Borings', len(df['Boring No.'].unique())])
        summary_data.append(['Total Test Pits', len(tp_clean)])
        
        summary_df = pd.DataFrame(summary_data[1:], columns=summary_data[0])
        summary_df.to_excel(writer, sheet_name='FINAL SUMMARY', index=False)
        
    
    buffer.seek(0)
    return buffer

def process_kmz_coordinates(kmz_file):
    """Process KMZ file and create coordinate DataFrames"""
    import tempfile
    import os
    
    # Save uploaded KMZ file to temporary location
    with tempfile.NamedTemporaryFile(delete=False, suffix='.kmz') as tmp_file:
        tmp_file.write(kmz_file.getvalue())
        tmp_path = tmp_file.name
    
    try:
        # Extract coordinates from KMZ
        coordinates = extract_coordinates_from_kmz(tmp_path)
        
        if not coordinates:
            st.error("No valid placemarks found in KMZ file")
            return None, None, None
        
        # Group coordinates by type
        boring_coords = []
        plt_coords = []
        tp_coords = []
        
        for coord in coordinates:
            placemark_id = coord['Placemark_ID']
            prefix = placemark_id.split('-')[0].upper()
            
            coord_data = {
                'Boring No.' if prefix == 'B' else 'Test Pit No.' if prefix == 'TP' else 'Pile ID': placemark_id,
                'WGS 84': coord['Latitude'],
                'Unnamed: 2': coord['Longitude']  # Using same column name as Excel format
            }
            
            if prefix == 'B':
                boring_coords.append(coord_data)
            elif prefix.startswith('PLT'):
                plt_coords.append(coord_data)
            elif prefix == 'TP':
                tp_coords.append(coord_data)
        
        # Create DataFrames
        coords_df = pd.DataFrame(boring_coords) if boring_coords else pd.DataFrame(columns=['Boring No.', 'WGS 84', 'Unnamed: 2'])
        plt_df = pd.DataFrame(plt_coords) if plt_coords else pd.DataFrame(columns=['Pile ID', 'WGS 84', 'Unnamed: 2'])
        tp_df = pd.DataFrame(tp_coords) if tp_coords else pd.DataFrame(columns=['Test Pit No.', 'WGS 84', 'Unnamed: 2'])
        
        return coords_df, plt_df, tp_df
        
    finally:
        # Clean up temporary file
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)

def create_zone_kmz(analysis_df, plt_clean, zone_classifications, project_boundary_kmz=None):
    """Create KMZ file with non-overlapping colored polygons for weak and strong zones, 
    clipped to project boundary if provided"""
    import tempfile
    import os
    from sklearn.cluster import DBSCAN
    from geopy.distance import geodesic
    
    # Create KML content
    kml_content = '''<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>PLT Zone Analysis</name>
    <description>Non-overlapping Weak and Strong Zones based on PLT Analysis</description>
    
    <!-- Weak Zone Style -->
    <Style id="weakZoneStyle">
      <PolyStyle>
        <color>7f0080ff</color>
        <fill>1</fill>
        <outline>1</outline>
      </PolyStyle>
      <LineStyle>
        <color>ff0080ff</color>
        <width>2</width>
      </LineStyle>
    </Style>
    
    <!-- Strong Zone Style -->
    <Style id="strongZoneStyle">
      <PolyStyle>
        <color>7fff8000</color>
        <fill>1</fill>
        <outline>1</outline>
      </PolyStyle>
      <LineStyle>
        <color>ffff8000</color>
        <width>2</width>
      </LineStyle>
    </Style>
    
'''
    
    def create_territorial_zones(all_plt_coords, all_plt_ids, all_plt_zones, project_boundary):
        """Create territorial zones that completely fill the project area based on PLT classifications"""
        
        if not all_plt_coords or len(all_plt_coords) < 1:
            return {}
        
        if not project_boundary:
            st.error("❌ Project boundary is required for territorial zone creation")
            return {}
        
        try:
            st.info(f"🗺️ Creating complete territorial coverage for {len(all_plt_coords)} PLTs within project boundary")
            
            # Convert coordinates to numpy array (lon, lat)
            plt_points = np.array([[lon, lat] for lat, lon in all_plt_coords])
            
            # Get project boundary bounds
            bounds = project_boundary.bounds
            min_x, min_y, max_x, max_y = bounds
            
            # Create a dense grid of points within the project boundary
            grid_resolution = 100  # Number of points along each axis
            x_coords = np.linspace(min_x, max_x, grid_resolution)
            y_coords = np.linspace(min_y, max_y, grid_resolution)
            
            # Create grid points and filter to only those inside the boundary
            grid_points = []
            for x in x_coords:
                for y in y_coords:
                    point = Point(x, y)
                    if project_boundary.contains(point) or project_boundary.touches(point):
                        grid_points.append([x, y])
            
            if not grid_points:
                st.error("❌ No grid points found within project boundary")
                return {}
            
            grid_array = np.array(grid_points)
            st.info(f"📊 Created {len(grid_points)} grid points within boundary")
            
            # For each grid point, find the nearest PLT and assign its zone
            from scipy.spatial.distance import cdist
            
            # Calculate distances from each grid point to each PLT
            distances = cdist(grid_array, plt_points)
            
            # Find nearest PLT for each grid point
            nearest_plt_indices = np.argmin(distances, axis=1)
            
            # Assign zones based on nearest PLT
            grid_zones = [all_plt_zones[idx] for idx in nearest_plt_indices]
            
            # Group grid points by zone type
            weak_points = []
            strong_points = []
            
            for i, zone in enumerate(grid_zones):
                if zone == 'Weak Zone':
                    weak_points.append(grid_points[i])
                elif zone == 'Strong Zone':
                    strong_points.append(grid_points[i])
            
            # Create zone polygons with no overlaps and straight lines
            zone_polygons = {'Weak Zone': [], 'Strong Zone': []}
            created_zones = []  # Track created zones to prevent overlaps
            
            # Create polygons for each zone type
            for zone_type, points_list in [('Weak Zone', weak_points), ('Strong Zone', strong_points)]:
                if len(points_list) > 0:
                    try:
                        # Convert points to shapely Points
                        shapely_points = [Point(x, y) for x, y in points_list]
                        
                        # Create a union of small buffers around each point
                        buffer_size = (max_x - min_x) / (grid_resolution * 1.5)  # Slightly overlapping buffers
                        buffered_points = [point.buffer(buffer_size) for point in shapely_points]
                        
                        # Union all the buffers to create a continuous zone
                        zone_union = unary_union(buffered_points)
                        
                        # Clip to project boundary
                        clipped_zone = zone_union.intersection(project_boundary)
                        
                        # Remove overlaps with previously created zones
                        if created_zones:
                            existing_zones_union = unary_union(created_zones)
                            clipped_zone = clipped_zone.difference(existing_zones_union)
                        
                        # Simplify to create straighter lines (increased tolerance for straighter lines)
                        if not clipped_zone.is_empty:
                            simplified_zone = clipped_zone.simplify(tolerance=(max_x - min_x) / 300, preserve_topology=True)
                            
                            if not simplified_zone.is_empty:
                                # Handle different geometry types
                                if isinstance(simplified_zone, ShapelyPolygon):
                                    polygons_to_add = [simplified_zone]
                                elif isinstance(simplified_zone, MultiPolygon):
                                    polygons_to_add = list(simplified_zone.geoms)
                                else:
                                    continue
                                
                                # Add each polygon
                                for poly in polygons_to_add:
                                    if isinstance(poly, ShapelyPolygon) and not poly.is_empty and poly.area > (buffer_size * buffer_size):  # Filter out tiny polygons
                                        # Get PLTs that contributed to this zone
                                        contributing_plts = []
                                        for i, plt_zone in enumerate(all_plt_zones):
                                            if plt_zone == zone_type:
                                                plt_point = Point(all_plt_coords[i][1], all_plt_coords[i][0])  # lon, lat
                                                if poly.contains(plt_point) or poly.distance(plt_point) < buffer_size * 2:
                                                    contributing_plts.append(all_plt_ids[i])
                                        
                                        zone_polygons[zone_type].append({
                                            'polygon': poly,
                                            'plt_ids': contributing_plts,
                                            'coordinates': list(poly.exterior.coords[:-1])
                                        })
                                        
                                        # Add to created zones to prevent future overlaps
                                        created_zones.append(poly)
                    
                    except Exception as e:
                        st.warning(f"Error creating {zone_type} polygon: {str(e)}")
                        continue
            
            # Verify complete coverage by checking if zones cover the entire boundary
            all_zone_polys = []
            for zone_type in ['Weak Zone', 'Strong Zone']:
                for item in zone_polygons.get(zone_type, []):
                    all_zone_polys.append(item['polygon'])
            
            if all_zone_polys:
                total_coverage = unary_union(all_zone_polys)
                coverage_area = total_coverage.area
                boundary_area = project_boundary.area
                coverage_percent = (coverage_area / boundary_area) * 100
                
                st.success(f"✅ Zone coverage: {coverage_percent:.1f}% of project boundary")
                
                if coverage_percent < 95:
                    st.warning("⚠️ Coverage is incomplete - some areas may not be assigned to zones")
            
            # Report results
            weak_count = len(zone_polygons.get('Weak Zone', []))
            strong_count = len(zone_polygons.get('Strong Zone', []))
            st.success(f"✅ Created {weak_count} weak zone polygons and {strong_count} strong zone polygons")
            
            return zone_polygons
            
        except Exception as e:
            st.error(f"Could not create territorial zones: {str(e)}")
            return {}
    
    def extract_project_boundary(kmz_file):
        """Extract project boundary polygon from KMZ file if it exists"""
        if not kmz_file:
            return None
            
        try:
            # Save uploaded KMZ file to temporary location
            with tempfile.NamedTemporaryFile(delete=False, suffix='.kmz') as tmp_file:
                tmp_file.write(kmz_file.getvalue())
                tmp_path = tmp_file.name
            
            try:
                with zipfile.ZipFile(tmp_path, 'r') as kmz:
                    kml_files = [f for f in kmz.namelist() if f.endswith('.kml')]
                    if not kml_files:
                        return None
                    
                    with kmz.open(kml_files[0]) as kml_file:
                        kml_content = kml_file.read().decode('utf-8')
                
                root = ET.fromstring(kml_content)
                namespace = {'kml': 'http://www.opengis.net/kml/2.2'}
                
                # Look for folders first (like "project boundaries")
                folders = root.findall('.//kml:Folder', namespace)
                boundary_placemarks = []
                
                for folder in folders:
                    folder_name_elem = folder.find('kml:name', namespace)
                    if folder_name_elem is not None:
                        folder_name = folder_name_elem.text.lower()
                        if 'project' in folder_name and 'bound' in folder_name:
                            # Found project boundaries folder
                            placemarks = folder.findall('.//kml:Placemark', namespace)
                            boundary_placemarks.extend(placemarks)
                            st.info(f"📁 Found project boundaries folder: {folder_name_elem.text}")
                
                # If no folder found, look for all placemarks with boundary-related names
                if not boundary_placemarks:
                    all_placemarks = root.findall('.//kml:Placemark', namespace)
                    for placemark in all_placemarks:
                        name_elem = placemark.find('kml:name', namespace)
                        if name_elem is not None:
                            name = name_elem.text.lower()
                            if any(keyword in name for keyword in ['boundary', 'project', 'limit', 'perimeter']):
                                boundary_placemarks.append(placemark)
                
                # Process boundary placemarks to find polygons
                for placemark in boundary_placemarks:
                    name_elem = placemark.find('kml:name', namespace)
                    placemark_name = name_elem.text if name_elem is not None else "Unknown"
                    
                    # Look for polygon coordinates
                    polygon_elem = placemark.find('.//kml:Polygon/kml:outerBoundaryIs/kml:LinearRing/kml:coordinates', namespace)
                    if polygon_elem is not None:
                        coords_text = polygon_elem.text.strip()
                        if coords_text:
                            # Parse coordinates
                            coord_pairs = []
                            for coord_str in coords_text.split():
                                parts = coord_str.split(',')
                                if len(parts) >= 2:
                                    try:
                                        lon, lat = float(parts[0]), float(parts[1])
                                        coord_pairs.append((lon, lat))
                                    except ValueError:
                                        continue
                            
                            if len(coord_pairs) >= 3:
                                st.success(f"🎯 Using project boundary: {placemark_name}")
                                return ShapelyPolygon(coord_pairs)
                
                st.warning("⚠️ No project boundary polygon found in KMZ file")
                
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
                    
        except Exception as e:
            st.warning(f"Could not extract project boundary: {str(e)}")
            
        return None
    
    def create_buffer_polygon(center_coords, radius_feet=200):
        """Create a circular buffer polygon around a point or centroid"""
        from math import cos, sin, pi
        
        lat, lon = center_coords
        
        # Convert radius from feet to degrees (approximate)
        radius_deg = radius_feet / 364000
        
        # Create circle points
        points = []
        for i in range(16):  # 16-sided polygon for smooth circle
            angle = 2 * pi * i / 16
            point_lat = lat + radius_deg * cos(angle)
            point_lon = lon + radius_deg * sin(angle) / cos(lat * pi / 180)
            points.append([point_lon, point_lat])
        
        return points
    
    def clip_polygon_to_boundary(polygon_points, boundary_polygon):
        """Clip a polygon to the project boundary"""
        if not boundary_polygon:
            return polygon_points
            
        try:
            # Convert polygon points to Shapely polygon
            if len(polygon_points) < 3:
                return polygon_points
                
            zone_polygon = ShapelyPolygon(polygon_points)
            
            # Clip to boundary
            clipped = zone_polygon.intersection(boundary_polygon)
            
            # Handle different geometry types
            if clipped.is_empty:
                return polygon_points  # Return original if no intersection
            elif isinstance(clipped, ShapelyPolygon):
                return list(clipped.exterior.coords[:-1])  # Remove duplicate last point
            elif isinstance(clipped, MultiPolygon):
                # Use the largest polygon if multiple
                largest = max(clipped.geoms, key=lambda p: p.area)
                return list(largest.exterior.coords[:-1])
            else:
                return polygon_points  # Fallback to original
                
        except Exception as e:
            st.warning(f"Could not clip polygon to boundary: {str(e)}")
            return polygon_points
    
    # Extract project boundary if KMZ file is provided
    project_boundary = extract_project_boundary(project_boundary_kmz)
    if project_boundary:
        st.info("🎯 Project boundary detected - territorial zones will be clipped to boundary")
    
    # Collect ALL PLT data for territorial zone creation
    all_plt_coords = []
    all_plt_ids = []
    all_plt_zones = []
    
    # Get all PLTs with classifications
    classified_plts = analysis_df[analysis_df['Zone_Classification'].isin(['Weak Zone', 'Strong Zone'])]
    
    for _, row in classified_plts.iterrows():
        plt_id = row['PLT_Location']
        zone_type = row['Zone_Classification']
        
        plt_row = plt_clean[plt_clean['Pile ID'] == plt_id]
        if not plt_row.empty:
            lat = float(plt_row.iloc[0]['WGS 84'])
            lon = float(plt_row.iloc[0]['Unnamed: 2'])
            all_plt_coords.append([lat, lon])
            all_plt_ids.append(plt_id)
            all_plt_zones.append(zone_type)
    
    if len(all_plt_coords) >= 2:
        try:
            # Create territorial zones that fill the entire project area
            territorial_zones = create_territorial_zones(all_plt_coords, all_plt_ids, all_plt_zones, project_boundary)
            
            # Add territorial zones to KML
            for zone_type in ['Weak Zone', 'Strong Zone']:
                if zone_type in territorial_zones and territorial_zones[zone_type]:
                    style_id = "weakZoneStyle" if zone_type == "Weak Zone" else "strongZoneStyle"
                    color_name = "Orange" if zone_type == "Weak Zone" else "Blue"
                    
                    # Merge adjacent polygons of the same type for cleaner output
                    zone_polygons = [item['polygon'] for item in territorial_zones[zone_type]]
                    
                    try:
                        # Union all polygons of the same type
                        merged_zones = unary_union(zone_polygons)
                        
                        # Handle different geometry types
                        if isinstance(merged_zones, ShapelyPolygon):
                            polygons_to_add = [merged_zones]
                        elif isinstance(merged_zones, MultiPolygon):
                            polygons_to_add = list(merged_zones.geoms)
                        else:
                            polygons_to_add = zone_polygons  # Fallback to individual polygons
                        
                        # Add each polygon to KML
                        for poly_idx, polygon in enumerate(polygons_to_add):
                            if isinstance(polygon, ShapelyPolygon) and not polygon.is_empty:
                                polygon_points = list(polygon.exterior.coords[:-1])
                                
                                # Create polygon coordinates string
                                coord_string = ' '.join([f"{lon},{lat},0" for lon, lat in polygon_points])
                                coord_string += f" {polygon_points[0][0]},{polygon_points[0][1]},0"  # Close polygon
                                
                                # Get PLTs in this polygon area
                                plt_list = []
                                for i, (plt_lat, plt_lon) in enumerate(all_plt_coords):
                                    if all_plt_zones[i] == zone_type:
                                        plt_point = Point(plt_lon, plt_lat)
                                        if polygon.contains(plt_point) or polygon.touches(plt_point):
                                            plt_list.append(all_plt_ids[i])
                                
                                zone_name = f"{zone_type}" if len(polygons_to_add) == 1 else f"{zone_type} - Area {poly_idx + 1}"
                                plt_description = f"Territorial zone containing PLTs: {', '.join(plt_list)}" if plt_list else f"Territorial {zone_type.lower()}"
                                
                                kml_content += f'''
    <Placemark>
      <name>{zone_name} ({color_name})</name>
      <description>{plt_description}</description>
      <styleUrl>#{style_id}</styleUrl>
      <Polygon>
        <extrude>0</extrude>
        <altitudeMode>clampToGround</altitudeMode>
        <outerBoundaryIs>
          <LinearRing>
            <coordinates>{coord_string}</coordinates>
          </LinearRing>
        </outerBoundaryIs>
      </Polygon>
    </Placemark>
'''
                    except Exception as e:
                        st.warning(f"Could not merge {zone_type} polygons: {str(e)}")
                        # Fallback: add individual polygons
                        for item in territorial_zones[zone_type]:
                            polygon_points = item['coordinates']
                            plt_list = item['plt_ids']
                            
                            coord_string = ' '.join([f"{lon},{lat},0" for lon, lat in polygon_points])
                            coord_string += f" {polygon_points[0][0]},{polygon_points[0][1]},0"
                            
                            kml_content += f'''
    <Placemark>
      <name>{zone_type} ({color_name})</name>
      <description>Territorial zone containing PLTs: {', '.join(plt_list)}</description>
      <styleUrl>#{style_id}</styleUrl>
      <Polygon>
        <extrude>0</extrude>
        <altitudeMode>clampToGround</altitudeMode>
        <outerBoundaryIs>
          <LinearRing>
            <coordinates>{coord_string}</coordinates>
          </LinearRing>
        </outerBoundaryIs>
      </Polygon>
    </Placemark>
'''
                        
        except Exception as e:
            st.warning(f"Could not create territorial zones: {str(e)}")
    else:
        st.warning("Need at least 2 classified PLTs to create territorial zones")
    
    kml_content += '''
  </Document>
</kml>'''
    
    # Create KMZ file
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as kmz:
        kmz.writestr('doc.kml', kml_content)
    
    buffer.seek(0)
    return buffer

def process_data_and_create_map(coords_file, kmz_file, borings_file, plt_data_file, proximity_distance):
    """Process uploaded files and create the interactive map"""
    
    try:
        # Load the coordinate data
        with st.spinner("Loading coordinate data..."):
            if coords_file is not None:
                # Load from Excel file
                coords_df = pd.read_excel(coords_file)
                plt_df = pd.read_excel(coords_file, sheet_name="PLT_Points")
                tp_df = pd.read_excel(coords_file, sheet_name="TP_Points")
            elif kmz_file is not None:
                # Load from KMZ file
                coords_df, plt_df, tp_df = process_kmz_coordinates(kmz_file)
                if coords_df is None:
                    return None
            else:
                st.error("Please upload either an Excel coordinate file or a KMZ file")
                return None
        
        with st.spinner("Loading boring logs..."):
            logs_df = pd.read_csv(borings_file)
        
        with st.spinner("Loading PLT test data..."):
            plt_data_df = pd.read_excel(plt_data_file)
        
        # Merge boring coordinates with log data
        df = pd.merge(coords_df, logs_df, left_on="Boring No.", right_on="PointID", how="inner")
        
        if df.empty:
            st.error("No matching data found between coordinates and boring logs. Please check your column names.")
            return None
        
        # Center the map around the average lat/lon
        center_lat = df["WGS 84"].mean()
        center_lon = df["Unnamed: 2"].mean()
        
        # Create the map
        m = folium.Map(location=[center_lat, center_lon], zoom_start=16)
        
        # Add boring markers
        with st.spinner("Adding boring markers..."):
            for boring_id in df['Boring No.'].unique():
                boring_data = df[df['Boring No.'] == boring_id]
                
                lat = boring_data.iloc[0]["WGS 84"]
                lon = boring_data.iloc[0]["Unnamed: 2"]
                
                # Build detailed popup with all layers
                popup_text = f"<b>Boring ID:</b> {boring_id}<br><br>"
                popup_text += "<table style='font-size:12px; border-collapse:collapse;'>"
                popup_text += "<tr style='background:#f0f0f0;'><th>Depth (m)</th><th>Soil Type</th><th>SPT N</th><th>Moisture %</th><th>Blows</th></tr>"
                
                for _, row in boring_data.iterrows():
                    depth_range = f"{row['Top of Layer']:.1f}-{row['Bottom of Layer']:.1f}"
                    soil_type = str(row['USCS_Name'])[:20]
                    n_value = row['N'] if pd.notna(row['N']) else '-'
                    moisture = f"{float(row['Moisture_Content']):.1f}" if pd.notna(row['Moisture_Content']) and str(row['Moisture_Content']).replace('.','').isdigit() else '-'
                    
                    blows = []
                    for blow_col in ['Blows 1st', 'Blows 2nd', 'Blows 3rd']:
                        if pd.notna(row[blow_col]):
                            blows.append(str(int(row[blow_col])))
                    blow_text = '-'.join(blows) if blows else '-'
                    
                    popup_text += f"<tr><td>{depth_range}</td><td>{soil_type}</td><td>{n_value}</td><td>{moisture}</td><td>{blow_text}</td></tr>"
                
                popup_text += "</table>"
                
                folium.Marker(
                    location=[lat, lon],
                    popup=folium.Popup(popup_text, max_width=400),
                    icon=folium.Icon(color="blue", icon="info-sign")
                ).add_to(m)
        
        # Process PLT test data
        plt_headers = plt_data_df.iloc[6].tolist()
        plt_test_data = plt_data_df.iloc[7:].copy()
        plt_test_data.columns = plt_headers
        plt_test_data = plt_test_data.dropna(subset=['Pile ID'])
        
        # Add PLT markers
        plt_clean = plt_df.dropna(subset=['WGS 84', 'Unnamed: 2'])
        plt_clean = plt_clean[plt_clean['WGS 84'] != 'Latitude']
        
        with st.spinner("Adding PLT markers..."):
            for _, plt_row in plt_clean.iterrows():
                plt_id = plt_row['Pile ID']
                lat = plt_row["WGS 84"]
                lon = plt_row["Unnamed: 2"]
                
                plt_test_matches = plt_test_data[plt_test_data['Pile ID'].str.startswith(str(plt_id), na=False)]
                
                if not plt_test_matches.empty:
                    popup_text = f"""
                    <b>PLT Location:</b> {plt_id}<br>
                    <b>Coordinates:</b> {lat:.6f}, {lon:.6f}<br><br>
                    <b>PLT Test Results:</b><br>
                    """
                    
                    for _, test_data in plt_test_matches.iterrows():
                        test_id = test_data['Pile ID']
                        if test_id == 'Pile ID':
                            continue
                        
                        # Extract test values with full detail like original
                        max_vertical_load = test_data.get('Max. Vertical Load (lb)', 'N/A')
                        max_vertical_displacement = test_data.get(' Max. Vertical Displacement (in)', 'N/A')
                        max_compression_load = test_data.get('Max. Compression Load (lb)', 'N/A')
                        max_compression_displacement = test_data.get('Max. Compression Displacement (in.)', 'N/A')
                        
                        # Lateral load data - using column positions based on Excel structure
                        try:
                            max_lateral_load_g1 = test_data.iloc[8] if len(test_data) > 8 else 'N/A'
                            max_lateral_displacement_g1 = test_data.iloc[9] if len(test_data) > 9 else 'N/A'
                            max_lateral_load_g2 = test_data.iloc[11] if len(test_data) > 11 else 'N/A'
                            max_lateral_displacement_g2 = test_data.iloc[12] if len(test_data) > 12 else 'N/A'
                        except (IndexError, KeyError):
                            max_lateral_load_g1 = max_lateral_displacement_g1 = 'N/A'
                            max_lateral_load_g2 = max_lateral_displacement_g2 = 'N/A'
                        
                        # Format the values
                        if pd.notna(max_vertical_load) and max_vertical_load != 'N/A':
                            max_vertical_load = f"{float(max_vertical_load):,.0f} lb"
                        if pd.notna(max_vertical_displacement) and max_vertical_displacement != 'N/A':
                            max_vertical_displacement = f"{float(max_vertical_displacement):.2f} in"
                        if pd.notna(max_compression_load) and max_compression_load != 'N/A':
                            max_compression_load = f"{float(max_compression_load):,.0f} lb"
                        if pd.notna(max_compression_displacement) and max_compression_displacement != 'N/A':
                            max_compression_displacement = f"{float(max_compression_displacement):.2f} in"
                        
                        # Format lateral load values with proper error handling
                        try:
                            if max_lateral_load_g1 != 'N/A' and str(max_lateral_load_g1) != 'nan' and max_lateral_load_g1 is not None:
                                max_lateral_load_g1 = f"{float(max_lateral_load_g1):,.0f} lb"
                        except (ValueError, TypeError):
                            max_lateral_load_g1 = 'N/A'
                            
                        try:
                            if max_lateral_displacement_g1 != 'N/A' and str(max_lateral_displacement_g1) != 'nan' and max_lateral_displacement_g1 is not None:
                                max_lateral_displacement_g1 = f"{float(max_lateral_displacement_g1):.2f} in"
                        except (ValueError, TypeError):
                            max_lateral_displacement_g1 = 'N/A'
                            
                        try:
                            if max_lateral_load_g2 != 'N/A' and str(max_lateral_load_g2) != 'nan' and max_lateral_load_g2 is not None:
                                max_lateral_load_g2 = f"{float(max_lateral_load_g2):,.0f} lb"
                        except (ValueError, TypeError):
                            max_lateral_load_g2 = 'N/A'
                            
                        try:
                            if max_lateral_displacement_g2 != 'N/A' and str(max_lateral_displacement_g2) != 'nan' and max_lateral_displacement_g2 is not None:
                                max_lateral_displacement_g2 = f"{float(max_lateral_displacement_g2):.2f} in"
                        except (ValueError, TypeError):
                            max_lateral_displacement_g2 = 'N/A'
                        
                        popup_text += f"""
                        <b>{test_id}:</b><br>
                        <table style='font-size:11px; border-collapse:collapse; margin:5px 0;'>
                        <tr style='background:#f0f0f0;'><th style='padding:2px; border:1px solid #ccc;'>Parameter</th><th style='padding:2px; border:1px solid #ccc;'>Value</th></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Vertical Load</td><td style='padding:2px; border:1px solid #ccc;'>{max_vertical_load}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Vertical Displacement</td><td style='padding:2px; border:1px solid #ccc;'>{max_vertical_displacement}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Compression Load</td><td style='padding:2px; border:1px solid #ccc;'>{max_compression_load}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Compression Displacement</td><td style='padding:2px; border:1px solid #ccc;'>{max_compression_displacement}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Lateral Load G1 (4" above grade)</td><td style='padding:2px; border:1px solid #ccc;'>{max_lateral_load_g1}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Lateral Displacement G1 (4" above grade)</td><td style='padding:2px; border:1px solid #ccc;'>{max_lateral_displacement_g1}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Lateral Load G2 (4' above grade)</td><td style='padding:2px; border:1px solid #ccc;'>{max_lateral_load_g2}</td></tr>
                        <tr><td style='padding:2px; border:1px solid #ccc;'>Max Lateral Displacement G2 (4' above grade)</td><td style='padding:2px; border:1px solid #ccc;'>{max_lateral_displacement_g2}</td></tr>
                        </table>
                        """
                else:
                    popup_text = f"""
                    <b>PLT Location:</b> {plt_id}<br>
                    <b>Coordinates:</b> {lat:.6f}, {lon:.6f}<br><br>
                    <b>Status:</b> No test data available<br>
                    <i>PLT test data not found for this location</i>
                    """
                
                folium.Marker(
                    location=[lat, lon],
                    popup=folium.Popup(popup_text, max_width=450),
                    icon=folium.Icon(color="green", icon="cog")
                ).add_to(m)
        
        # Add test pit markers
        tp_clean = tp_df.dropna(subset=['WGS 84', 'Unnamed: 2'])
        tp_clean = tp_clean[tp_clean['WGS 84'] != 'Latitude']
        
        with st.spinner("Adding test pit markers..."):
            for _, tp_row in tp_clean.iterrows():
                tp_id = tp_row['Test Pit No.']
                lat = tp_row["WGS 84"]
                lon = tp_row["Unnamed: 2"]
                
                popup_text = f"""
                <b>Test Pit:</b> {tp_id}<br>
                <b>Coordinates:</b> {lat:.6f}, {lon:.6f}<br>
                <b>Type:</b> Test Pit Investigation
                """
                
                folium.Marker(
                    location=[lat, lon],
                    popup=folium.Popup(popup_text, max_width=300),
                    icon=folium.Icon(color="orange", icon="triangle-top")
                ).add_to(m)
        
        # Proximity Analysis
        with st.spinner("Performing proximity analysis..."):
            plt_proximity_results = []
            
            for _, plt_row in plt_clean.iterrows():
                plt_id = plt_row['Pile ID']
                plt_lat = plt_row["WGS 84"]
                plt_lon = plt_row["Unnamed: 2"]
                
                nearby_borings = []
                nearby_test_pits = []
                
                # Check distance to all borings
                for boring_id in df['Boring No.'].unique():
                    boring_data = df[df['Boring No.'] == boring_id].iloc[0]
                    boring_lat = boring_data["WGS 84"]
                    boring_lon = boring_data["Unnamed: 2"]
                    
                    distance = calculate_distance_feet(plt_lat, plt_lon, boring_lat, boring_lon)
                    if distance <= proximity_distance:
                        nearby_borings.append((boring_id, distance))
                
                # Check distance to all test pits
                for _, tp_row in tp_clean.iterrows():
                    tp_id = tp_row['Test Pit No.']
                    tp_lat = tp_row["WGS 84"]
                    tp_lon = tp_row["Unnamed: 2"]
                    
                    distance = calculate_distance_feet(plt_lat, plt_lon, tp_lat, tp_lon)
                    if distance <= proximity_distance:
                        nearby_test_pits.append((tp_id, distance))
                
                plt_proximity_results.append({
                    'PLT_ID': plt_id,
                    'Nearby_Borings': nearby_borings,
                    'Nearby_Test_Pits': nearby_test_pits,
                    'Has_Nearby_Investigation': len(nearby_borings) > 0 or len(nearby_test_pits) > 0
                })
            
            # Add proximity lines to map
            for result in plt_proximity_results:
                if result['Has_Nearby_Investigation']:
                    plt_row = plt_clean[plt_clean['Pile ID'] == result['PLT_ID']].iloc[0]
                    plt_lat = plt_row["WGS 84"]
                    plt_lon = plt_row["Unnamed: 2"]
                    
                    # Draw lines to nearby borings
                    for boring_id, distance in result['Nearby_Borings']:
                        boring_data = df[df['Boring No.'] == boring_id].iloc[0]
                        boring_lat = boring_data["WGS 84"]
                        boring_lon = boring_data["Unnamed: 2"]
                        
                        folium.PolyLine(
                            locations=[[plt_lat, plt_lon], [boring_lat, boring_lon]],
                            color='blue',
                            weight=2,
                            opacity=0.6,
                            popup=f"PLT {result['PLT_ID']} ↔ Boring {boring_id}: {distance:.1f} ft"
                        ).add_to(m)
                    
                    # Draw lines to nearby test pits
                    for tp_id, distance in result['Nearby_Test_Pits']:
                        tp_row = tp_clean[tp_clean['Test Pit No.'] == tp_id].iloc[0]
                        tp_lat = tp_row["WGS 84"]
                        tp_lon = tp_row["Unnamed: 2"]
                        
                        folium.PolyLine(
                            locations=[[plt_lat, plt_lon], [tp_lat, tp_lon]],
                            color='orange',
                            weight=2,
                            opacity=0.6,
                            popup=f"PLT {result['PLT_ID']} ↔ Test Pit {tp_id}: {distance:.1f} ft"
                        ).add_to(m)
        
        return m, plt_proximity_results, df, plt_clean, tp_clean, plt_test_data
        
    except Exception as e:
        st.error(f"Error processing data: {str(e)}")
        st.error("Please check your file formats and column names.")
        return None

# Main application logic
if (coords_file or kmz_file) and borings_file and plt_data_file:
    
    # Process data and create map
    result = process_data_and_create_map(coords_file, kmz_file, borings_file, plt_data_file, proximity_distance)
    
    if result:
        m, plt_proximity_results, df, plt_clean, tp_clean, plt_test_data = result
        
        # Display the map
        st.header("🗺️ Interactive Site Map")
        st.markdown("**Legend:** 🔵 Borings | 🟢 PLT Locations | 🟠 Test Pits | Lines show proximity relationships")
        
        # Display map using streamlit-folium
        map_data = st_folium(m, width=1200, height=600)
        
        # PLT Data Validation and Debugging
        st.header("🔍 PLT Data Validation")
        
        # Show which PLTs are loaded from coordinates
        plt_coords_ids = sorted(plt_clean['Pile ID'].tolist())
        st.write(f"**PLT IDs found in coordinate file:** {len(plt_coords_ids)}")
        st.write(f"PLTs: {', '.join(map(str, plt_coords_ids))}")
        
        # Show which PLTs have test data
        plt_test_ids = sorted(plt_test_data['Pile ID'].dropna().unique().tolist())
        # Remove duplicates and clean up the list
        plt_test_base_ids = []
        for test_id in plt_test_ids:
            if pd.notna(test_id) and str(test_id) != 'Pile ID':
                base_id = str(test_id).replace('A', '').replace('B', '')
                if base_id not in plt_test_base_ids:
                    plt_test_base_ids.append(base_id)
        plt_test_base_ids = sorted(plt_test_base_ids)
        
        st.write(f"**PLT IDs with test data:** {len(plt_test_base_ids)}")
        st.write(f"PLTs: {', '.join(plt_test_base_ids)}")
        
        # Identify missing PLTs
        coords_set = set(map(str, plt_coords_ids))
        test_set = set(plt_test_base_ids)
        
        missing_test_data = coords_set - test_set
        missing_coordinates = test_set - coords_set
        
        if missing_test_data:
            st.warning(f"**⚠️ PLTs with coordinates but NO test data:** {', '.join(sorted(missing_test_data))}")
        
        if missing_coordinates:
            st.warning(f"**⚠️ PLTs with test data but NO coordinates:** {', '.join(sorted(missing_coordinates))}")
        
        if not missing_test_data and not missing_coordinates:
            st.success("✅ All PLTs have both coordinates and test data!")
        
        # Show expected PLT sequence
        if plt_coords_ids:
            try:
                plt_numbers = [int(str(x).replace('PLT-', '')) for x in plt_coords_ids if str(x).startswith('PLT-')]
                if plt_numbers:
                    expected_range = list(range(1, max(plt_numbers) + 1))
                    expected_plts = [f"PLT-{i:02d}" for i in expected_range]
                    actual_plts = [str(x) for x in plt_coords_ids if str(x).startswith('PLT-')]
                    missing_from_sequence = set(expected_plts) - set(actual_plts)
                    
                    if missing_from_sequence:
                        st.error(f"**❌ Missing PLTs from expected sequence:** {', '.join(sorted(missing_from_sequence))}")
                        
                        # Provide specific guidance for the mentioned PLTs
                        mentioned_missing = {'PLT-05', 'PLT-07', 'PLT-08'}
                        actual_missing = mentioned_missing.intersection(missing_from_sequence)
                        if actual_missing:
                            st.error(f"**🎯 Specifically mentioned missing PLTs:** {', '.join(sorted(actual_missing))}")
                            st.info("💡 **Solution:** These PLTs need to be added to your coordinate file's PLT_Points sheet with proper latitude/longitude coordinates.")
                        else:
                            # Check if mentioned PLTs are actually present
                            mentioned_present = mentioned_missing.intersection(set(actual_plts))
                            if mentioned_present:
                                st.success(f"**✅ Good news!** The mentioned PLTs are actually present: {', '.join(sorted(mentioned_present))}")
                                st.info("💡 They may not be visible due to missing test data or filtering. Check the test data file.")
                    else:
                        st.success("✅ All PLTs in expected sequence are present!")
            except (ValueError, TypeError) as e:
                st.warning(f"Could not analyze PLT sequence: {e}")
        
        # Helper section for adding missing PLT data
        with st.expander("🛠️ How to Add Missing PLT Data", expanded=False):
            st.markdown("""
            **If PLTs are missing from your analysis, here's how to add them:**
            
            ### 1. Missing Coordinates (PLT not showing on map)
            - Open your coordinates Excel file
            - Go to the `PLT_Points` sheet
            - Add a new row with:
              - `Pile ID`: PLT-XX (e.g., PLT-05)
              - `WGS 84`: Latitude coordinate
              - `Unnamed: 2`: Longitude coordinate
            
            ### 2. Missing Test Data (PLT shows but no popup data)
            - Open your PLT test data Excel file
            - Ensure row 6 contains the column headers
            - Add test data starting from row 7 with:
              - `Pile ID`: PLT-XXA and PLT-XXB for A and B variants
              - Test result columns (Max Vertical Load, Displacement, etc.)
            
            ### 3. Common Issues
            - **Formatting**: Ensure PLT IDs follow the exact format (PLT-01, PLT-02, etc.)
            - **Sheet Names**: Coordinate file must have `PLT_Points` and `TP_Points` sheets
            - **Data Alignment**: Test data headers must be in row 6, data starts row 7
            - **Missing Variants**: Each PLT should have both A and B test variants
            
            ### 4. Verification
            After adding data, re-upload your files and check the validation section above.
            """)

        # Display analysis results
        st.header("📊 Proximity Analysis Results")
        
        covered_plts = [r for r in plt_proximity_results if r['Has_Nearby_Investigation']]
        uncovered_plts = [r for r in plt_proximity_results if not r['Has_Nearby_Investigation']]
        
        col1, col2, col3 = st.columns(3)
        
        with col1:
            st.metric("Total PLTs", len(plt_proximity_results))
        
        with col2:
            st.metric("PLTs with Nearby Investigations", len(covered_plts))
        
        with col3:
            st.metric("PLTs without Nearby Investigations", len(uncovered_plts))
        
        # Detailed results in expandable sections
        if covered_plts:
            with st.expander(f"✅ PLTs WITH Nearby Investigations ({len(covered_plts)})", expanded=True):
                for result in covered_plts:
                    st.write(f"**{result['PLT_ID']}:**")
                    if result['Nearby_Borings']:
                        for boring_id, dist in result['Nearby_Borings']:
                            st.write(f"   - Boring {boring_id}: {dist:.1f} ft")
                    if result['Nearby_Test_Pits']:
                        for tp_id, dist in result['Nearby_Test_Pits']:
                            st.write(f"   - Test Pit {tp_id}: {dist:.1f} ft")
        
        if uncovered_plts:
            with st.expander(f"❌ PLTs WITHOUT Nearby Investigations ({len(uncovered_plts)})"):
                for result in uncovered_plts:
                    st.write(f"- {result['PLT_ID']}")
        
        # Data summary
        with st.expander("📋 Data Summary"):
            col1, col2 = st.columns(2)
            
            with col1:
                st.write("**Boring Data:**")
                st.write(f"- Total borings: {len(df['Boring No.'].unique())}")
                st.write(f"- Total soil layers: {len(df)}")
                
                st.write("**PLT Data:**")
                st.write(f"- Total PLT locations: {len(plt_clean)}")
            
            with col2:
                st.write("**Test Pit Data:**")
                st.write(f"- Total test pits: {len(tp_clean)}")
                
                st.write("**Analysis Settings:**")
                st.write(f"- Proximity distance: {proximity_distance} ft")
        
        # Excel Export Section
        st.header("📊 Export Analysis Results")
        st.markdown("Download a comprehensive Excel report with detailed proximity analysis results.")
        
        col1, col2 = st.columns([2, 1])
        
        with col1:
            st.markdown("""
            **Excel Report Contents:**
            - Summary sheet with key metrics
            - Detailed proximity analysis for each PLT
            - PLTs with nearby investigations
            - PLTs without coverage (requiring additional investigation)
            - Complete coordinate listings for all points
            """)
        
        with col2:
            # Generate Excel report
            with st.spinner("Generating Excel report..."):
                excel_buffer = create_excel_report(plt_proximity_results, df, plt_clean, tp_clean, proximity_distance, plt_test_data)
            
            # Create filename with timestamp
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"PLT_Proximity_Analysis_{proximity_distance}ft_{timestamp}.xlsx"
            
            st.download_button(
                label="📥 Download Excel Report",
                data=excel_buffer,
                file_name=filename,
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                help="Download comprehensive proximity analysis report"
            )
        
        # Interactive Data Analysis Section
        st.header("🔬 Interactive Data Analysis")
        st.markdown("Analyze PLT test data interactively - highlight zones and calculate statistics")
        st.info("📋 **Note:** This table now includes ALL PLTs with test data, regardless of whether they have nearby borings. PLTs without nearby borings will show 'None' for boring-related columns.")
        st.info("🆕 **Enhanced Boring Data:** The analysis now includes additional boring information: Graphic (USCS classification), Average N values for 0-5ft depth, and Average N values for 5-10ft depth from the nearest boring.")
        
        # Prepare data for interactive analysis - include ALL PLTs with test data
        analysis_data = []
        for result in plt_proximity_results:
            # Include ALL PLTs, not just those with nearby borings
            plt_row = plt_clean[plt_clean['Pile ID'] == result['PLT_ID']].iloc[0]
            plt_test_matches = plt_test_data[plt_test_data['Pile ID'].str.startswith(str(result['PLT_ID']), na=False)]
            
            for _, test_data in plt_test_matches.iterrows():
                test_id = test_data['Pile ID']
                if pd.isna(test_id) or test_id == 'Pile ID':
                    continue
                
                # Extract test values
                try:
                    vertical_load = float(test_data.get('Max. Vertical Load (lb)', 0)) if pd.notna(test_data.get('Max. Vertical Load (lb)')) else None
                    vertical_disp = float(test_data.get(' Max. Vertical Displacement (in)', 0)) if pd.notna(test_data.get(' Max. Vertical Displacement (in)')) else None
                    compression_load = float(test_data.get('Max. Compression Load (lb)', 0)) if pd.notna(test_data.get('Max. Compression Load (lb)')) else None
                    compression_disp = float(test_data.get('Max. Compression Displacement (in.)', 0)) if pd.notna(test_data.get('Max. Compression Displacement (in.)')) else None
                    
                    # Lateral data
                    lateral_g1_load = None
                    lateral_g1_disp = None
                    lateral_g2_load = None
                    lateral_g2_disp = None
                    
                    try:
                        if len(test_data) > 8:
                            lateral_g1_load = float(test_data.iloc[8]) if pd.notna(test_data.iloc[8]) and str(test_data.iloc[8]) != 'nan' else None
                        if len(test_data) > 9:
                            lateral_g1_disp = float(test_data.iloc[9]) if pd.notna(test_data.iloc[9]) and str(test_data.iloc[9]) != 'nan' else None
                        if len(test_data) > 11:
                            lateral_g2_load = float(test_data.iloc[11]) if pd.notna(test_data.iloc[11]) and str(test_data.iloc[11]) != 'nan' else None
                        if len(test_data) > 12:
                            lateral_g2_disp = float(test_data.iloc[12]) if pd.notna(test_data.iloc[12]) and str(test_data.iloc[12]) != 'nan' else None
                    except (IndexError, ValueError, TypeError):
                        pass
                    
                    # Find nearest boring info and extract additional data
                    nearest_boring = None
                    min_distance = float('inf')
                    boring_graphic = None
                    boring_avg_n_0_5 = None
                    boring_avg_n_5_10 = None
                    
                    for boring_id, distance in result['Nearby_Borings']:
                        if distance < min_distance:
                            min_distance = distance
                            nearest_boring = boring_id
                    
                    # Extract additional boring data if we have a nearest boring
                    if nearest_boring:
                        boring_data = df[df['Boring No.'] == nearest_boring]
                        if not boring_data.empty:
                            # Get graphic information (USCS classification)
                            if 'Graphic' in boring_data.columns:
                                # Use the most common graphic/USCS classification
                                boring_graphic = boring_data['Graphic'].mode().iloc[0] if not boring_data['Graphic'].empty else None
                            elif 'USCS_Name' in boring_data.columns:
                                # Fallback to USCS_Name if Graphic column doesn't exist
                                boring_graphic = boring_data['USCS_Name'].mode().iloc[0] if not boring_data['USCS_Name'].empty else None
                            
                            # Calculate average N values for depth ranges
                            if 'N' in boring_data.columns and 'Top of Layer' in boring_data.columns and 'Bottom of Layer' in boring_data.columns:
                                # 0-5 ft range
                                shallow_layers = boring_data[(boring_data['Top of Layer'] < 5) & (boring_data['Bottom of Layer'] > 0)]
                                if not shallow_layers.empty and shallow_layers['N'].notna().any():
                                    try:
                                        n_values = pd.to_numeric(shallow_layers['N'], errors='coerce')
                                        boring_avg_n_0_5 = round(n_values.mean(), 1) if not n_values.isna().all() else None
                                    except:
                                        boring_avg_n_0_5 = None
                                
                                # 5-10 ft range  
                                mid_layers = boring_data[(boring_data['Top of Layer'] < 10) & (boring_data['Bottom of Layer'] > 5)]
                                if not mid_layers.empty and mid_layers['N'].notna().any():
                                    try:
                                        n_values = pd.to_numeric(mid_layers['N'], errors='coerce')
                                        boring_avg_n_5_10 = round(n_values.mean(), 1) if not n_values.isna().all() else None
                                    except:
                                        boring_avg_n_5_10 = None
                    
                    # Determine PLT variant (A or B)
                    plt_variant = 'A' if str(test_id).endswith('A') else 'B' if str(test_id).endswith('B') else 'Unknown'
                    
                    analysis_data.append({
                        'Test_ID': test_id,
                        'PLT_Location': result['PLT_ID'],
                        'PLT_Variant': plt_variant,
                        'Nearest_Boring': nearest_boring,
                        'Distance_to_Boring': round(min_distance, 1) if min_distance != float('inf') else None,
                        'Boring_Graphic': boring_graphic,
                        'Boring_Avg_N_0_5ft': boring_avg_n_0_5,
                        'Boring_Avg_N_5_10ft': boring_avg_n_5_10,
                        'Max_Vertical_Load_lb': vertical_load,
                        'Max_Vertical_Displacement_in': vertical_disp,
                        'Max_Compression_Load_lb': compression_load,
                        'Max_Compression_Displacement_in': compression_disp,
                        'Max_Lateral_Load_G1_lb': lateral_g1_load,
                        'Max_Lateral_Displacement_G1_in': lateral_g1_disp,
                        'Max_Lateral_Load_G2_lb': lateral_g2_load,
                        'Max_Lateral_Displacement_G2_in': lateral_g2_disp,
                        'Zone_Classification': 'Unclassified'  # Default classification
                    })
                except (ValueError, TypeError):
                    continue
        
        if analysis_data:
            analysis_df = pd.DataFrame(analysis_data)
            
            # Initialize session state for row classifications
            if 'row_classifications' not in st.session_state:
                st.session_state.row_classifications = ['Unclassified'] * len(analysis_df)
            
            # Ensure session state matches current data
            if len(st.session_state.row_classifications) != len(analysis_df):
                st.session_state.row_classifications = ['Unclassified'] * len(analysis_df)
            
            # Zone Classification Interface
            st.subheader("🎨 Zone Classification")
            
            col1, col2, col3 = st.columns(3)
            
            with col1:
                st.markdown("**🟠 Weak Zones (Orange)**")
                weak_indices = st.multiselect(
                    "Select rows for Weak Zones:",
                    options=list(range(len(analysis_df))),
                    format_func=lambda x: f"Row {x+1}: {analysis_df.iloc[x]['Test_ID']}",
                    key="weak_zones"
                )
            
            with col2:
                st.markdown("**🔵 Strong Zones (Blue)**")
                strong_indices = st.multiselect(
                    "Select rows for Strong Zones:",
                    options=list(range(len(analysis_df))),
                    format_func=lambda x: f"Row {x+1}: {analysis_df.iloc[x]['Test_ID']}",
                    key="strong_zones"
                )
            
            with col3:
                if st.button("🔄 Clear All Classifications"):
                    st.session_state.row_classifications = ['Unclassified'] * len(analysis_df)
                    st.rerun()
            
            # Update classifications based on selections
            for i in range(len(analysis_df)):
                if i in weak_indices:
                    st.session_state.row_classifications[i] = 'Weak Zone'
                elif i in strong_indices:
                    st.session_state.row_classifications[i] = 'Strong Zone'
                else:
                    if st.session_state.row_classifications[i] in ['Weak Zone', 'Strong Zone']:
                        # Keep existing classification if not explicitly changed
                        pass
                    else:
                        st.session_state.row_classifications[i] = 'Unclassified'
            
            # Update dataframe with classifications
            analysis_df['Zone_Classification'] = st.session_state.row_classifications
            
            # Display the interactive table with color coding
            st.subheader("📊 Interactive Data Table")
            
            # Create a styled dataframe for display
            def highlight_zones(row):
                if row['Zone_Classification'] == 'Weak Zone':
                    return ['background-color: #FFE4B5'] * len(row)  # Light orange
                elif row['Zone_Classification'] == 'Strong Zone':
                    return ['background-color: #E6F3FF'] * len(row)  # Light blue
                else:
                    return [''] * len(row)
            
            def highlight_high_displacements(val, column_name):
                """Highlight displacement values >= 1.0 inch in bold red"""
                if column_name in ['Max_Vertical_Displacement_in', 'Max_Compression_Displacement_in']:
                    try:
                        if pd.notna(val) and float(val) >= 1.0:
                            return 'color: red; font-weight: bold;'
                    except (ValueError, TypeError):
                        pass
                return ''
            
            # Apply both zone highlighting and displacement highlighting
            styled_df = analysis_df.style.apply(highlight_zones, axis=1)
            
            # Apply displacement highlighting to specific columns
            displacement_columns = ['Max_Vertical_Displacement_in', 'Max_Compression_Displacement_in']
            for col in displacement_columns:
                if col in analysis_df.columns:
                    styled_df = styled_df.applymap(
                        lambda val: highlight_high_displacements(val, col), 
                        subset=[col]
                    )
            
            st.dataframe(styled_df, use_container_width=True, height=400)
            
            # Add a warning note about high displacements
            high_displacement_count = 0
            for col in displacement_columns:
                if col in analysis_df.columns:
                    high_values = pd.to_numeric(analysis_df[col], errors='coerce')
                    high_displacement_count += (high_values >= 1.0).sum()
            
            if high_displacement_count > 0:
                st.warning(f"⚠️ **Alert**: {high_displacement_count} test(s) show displacement ≥ 1.0 inch (highlighted in red). These may require engineering review.")
            
            # Statistical Analysis
            st.subheader("📈 Statistical Analysis")
            
            # Analysis options
            col1, col2 = st.columns(2)
            
            with col1:
                # Select columns for analysis
                numeric_columns = [
                    'Max_Vertical_Load_lb', 'Max_Vertical_Displacement_in',
                    'Max_Compression_Load_lb', 'Max_Compression_Displacement_in',
                    'Max_Lateral_Load_G1_lb', 'Max_Lateral_Displacement_G1_in',
                    'Max_Lateral_Load_G2_lb', 'Max_Lateral_Displacement_G2_in'
                ]
                
                selected_columns = st.multiselect(
                    "Select parameters for statistical analysis:",
                    options=numeric_columns,
                    default=['Max_Vertical_Load_lb', 'Max_Compression_Load_lb', 'Max_Lateral_Load_G1_lb'],
                    help="Choose which load/displacement parameters to analyze"
                )
            
            with col2:
                # PLT variant filter
                variant_options = ['All Variants', 'A Variant Only', 'B Variant Only', 'Compare A vs B']
                selected_variant_analysis = st.selectbox(
                    "PLT Variant Analysis:",
                    options=variant_options,
                    index=3,  # Default to "Compare A vs B"
                    help="Choose how to analyze PLT A and B variants"
                )
            
            if selected_columns:
                # Filter data based on variant selection
                if selected_variant_analysis == 'A Variant Only':
                    filtered_df = analysis_df[analysis_df['PLT_Variant'] == 'A']
                    variant_suffix = ' (A Variant)'
                elif selected_variant_analysis == 'B Variant Only':
                    filtered_df = analysis_df[analysis_df['PLT_Variant'] == 'B']
                    variant_suffix = ' (B Variant)'
                else:
                    filtered_df = analysis_df
                    variant_suffix = ''
                
                # Calculate statistics by zone and variant
                stats_data = []
                
                if selected_variant_analysis == 'Compare A vs B':
                    # Separate analysis for A and B variants
                    for variant in ['A', 'B']:
                        variant_data = analysis_df[analysis_df['PLT_Variant'] == variant]
                        if not variant_data.empty:
                            for zone in ['All Data', 'Weak Zone', 'Strong Zone', 'Unclassified']:
                                if zone == 'All Data':
                                    zone_data = variant_data
                                else:
                                    zone_data = variant_data[variant_data['Zone_Classification'] == zone]
                                
                                if not zone_data.empty:
                                    for col in selected_columns:
                                        values = pd.to_numeric(zone_data[col], errors='coerce').dropna()
                                        if not values.empty:
                                            # Count high displacements (≥1.0 inch) for displacement parameters
                                            high_displacement_count = 'N/A'
                                            if 'Displacement' in col and 'in' in col:
                                                high_displacement_count = int((values >= 1.0).sum())
                                            
                                            stats_data.append({
                                                'Zone': f"{zone} - Variant {variant}",
                                                'Parameter': col.replace('_', ' ').replace('lb', '(lb)').replace('in', '(in)'),
                                                'Count': len(values),
                                                'Minimum': round(values.min(), 2),
                                                'Average': round(values.mean(), 2),
                                                'Maximum': round(values.max(), 2),
                                                'Std Deviation': round(values.std(), 2) if len(values) > 1 else 0,
                                                'High Displacement Count (≥1.0")': high_displacement_count
                                            })
                else:
                    # Standard analysis with optional variant filtering
                    for zone in ['All Data', 'Weak Zone', 'Strong Zone', 'Unclassified']:
                        if zone == 'All Data':
                            zone_data = filtered_df
                        else:
                            zone_data = filtered_df[filtered_df['Zone_Classification'] == zone]
                        
                        if not zone_data.empty:
                            for col in selected_columns:
                                values = pd.to_numeric(zone_data[col], errors='coerce').dropna()
                                if not values.empty:
                                    # Count high displacements (≥1.0 inch) for displacement parameters
                                    high_displacement_count = 'N/A'
                                    if 'Displacement' in col and 'in' in col:
                                        high_displacement_count = int((values >= 1.0).sum())
                                    
                                    stats_data.append({
                                        'Zone': zone + variant_suffix,
                                        'Parameter': col.replace('_', ' ').replace('lb', '(lb)').replace('in', '(in)'),
                                        'Count': len(values),
                                        'Minimum': round(values.min(), 2),
                                        'Average': round(values.mean(), 2),
                                        'Maximum': round(values.max(), 2),
                                        'Std Deviation': round(values.std(), 2) if len(values) > 1 else 0,
                                        'High Displacement Count (≥1.0")': high_displacement_count
                                    })
                
                if stats_data:
                    stats_df = pd.DataFrame(stats_data)
                    
                    # Display statistics table
                    st.dataframe(stats_df, use_container_width=True)
                    
                    # Create visualization
                    if len(selected_columns) > 0:
                        st.subheader("📊 Data Visualization")
                        
                        # Box plots for selected parameters
                        for col in selected_columns[:3]:  # Limit to first 3 for readability
                            fig = go.Figure()
                            
                            if selected_variant_analysis == 'Compare A vs B':
                                # Create separate plots for A and B variants
                                for variant in ['A', 'B']:
                                    variant_data = analysis_df[analysis_df['PLT_Variant'] == variant]
                                    for zone in ['Weak Zone', 'Strong Zone', 'Unclassified']:
                                        zone_data = variant_data[variant_data['Zone_Classification'] == zone]
                                        if not zone_data.empty:
                                            values = pd.to_numeric(zone_data[col], errors='coerce').dropna()
                                            if not values.empty:
                                                # Different colors for zones, different patterns for variants
                                                base_color = '#FF8C00' if zone == 'Weak Zone' else '#4169E1' if zone == 'Strong Zone' else '#808080'
                                                # Make B variant slightly transparent
                                                opacity = 1.0 if variant == 'A' else 0.7
                                                
                                                fig.add_trace(go.Box(
                                                    y=values,
                                                    name=f"{zone} - {variant}",
                                                    marker_color=base_color,
                                                    opacity=opacity,
                                                    boxpoints='all',
                                                    jitter=0.3,
                                                    offsetgroup=variant,
                                                    legendgroup=variant
                                                ))
                                
                                title_suffix = " - A vs B Variants"
                            else:
                                # Standard visualization with optional variant filtering
                                for zone in ['Weak Zone', 'Strong Zone', 'Unclassified']:
                                    zone_data = filtered_df[filtered_df['Zone_Classification'] == zone]
                                    if not zone_data.empty:
                                        values = pd.to_numeric(zone_data[col], errors='coerce').dropna()
                                        if not values.empty:
                                            color = '#FF8C00' if zone == 'Weak Zone' else '#4169E1' if zone == 'Strong Zone' else '#808080'
                                            fig.add_trace(go.Box(
                                                y=values,
                                                name=zone,
                                                marker_color=color,
                                                boxpoints='all',
                                                jitter=0.3
                                            ))
                                
                                title_suffix = variant_suffix
                            
                            fig.update_layout(
                                title=f"{col.replace('_', ' ').replace('lb', '(lb)').replace('in', '(in)')} by Zone{title_suffix}",
                                yaxis_title=col.replace('_', ' '),
                                showlegend=True,
                                height=400,
                                boxmode='group' if selected_variant_analysis == 'Compare A vs B' else 'overlay'
                            )
                            
                            st.plotly_chart(fig, use_container_width=True)
                    
                    # Export enhanced data
                    st.subheader("📥 Export Enhanced Analysis")
                    
                    # Create enhanced Excel export
                    enhanced_buffer = io.BytesIO()
                    with pd.ExcelWriter(enhanced_buffer, engine='openpyxl') as writer:
                        # Main data with classifications
                        analysis_df.to_excel(writer, sheet_name='Classified Data', index=False)
                        
                        # Statistics summary
                        stats_df.to_excel(writer, sheet_name='Statistics Summary', index=False)
                        
                        # Zone summaries
                        for zone in ['Weak Zone', 'Strong Zone']:
                            zone_data = analysis_df[analysis_df['Zone_Classification'] == zone]
                            if not zone_data.empty:
                                zone_data.to_excel(writer, sheet_name=f'{zone} Data', index=False)
                        
                        # Variant-specific summaries
                        if selected_variant_analysis == 'Compare A vs B':
                            for variant in ['A', 'B']:
                                variant_data = analysis_df[analysis_df['PLT_Variant'] == variant]
                                if not variant_data.empty:
                                    variant_data.to_excel(writer, sheet_name=f'Variant {variant} Data', index=False)
                    
                    enhanced_buffer.seek(0)
                    
                    # Download button for enhanced analysis
                    enhanced_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                    enhanced_filename = f"Enhanced_PLT_Analysis_{enhanced_timestamp}.xlsx"
                    
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        st.download_button(
                            label="📊 Download Enhanced Analysis",
                            data=enhanced_buffer,
                            file_name=enhanced_filename,
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            help="Download analysis with zone classifications and statistics"
                        )
                    
                    with col2:
                        # Check if we have classified zones for KMZ export
                        weak_zones = analysis_df[analysis_df['Zone_Classification'] == 'Weak Zone']
                        strong_zones = analysis_df[analysis_df['Zone_Classification'] == 'Strong Zone']
                        
                        if not weak_zones.empty or not strong_zones.empty:
                            try:
                                # Generate KMZ with zone polygons
                                with st.spinner("Generating zone KMZ..."):
                                    # Use boundary KMZ file if provided, otherwise use coordinate KMZ file
                                    boundary_kmz = boundary_kmz_file if boundary_kmz_file is not None else (kmz_file if kmz_file is not None else None)
                                    kmz_buffer = create_zone_kmz(analysis_df, plt_clean, st.session_state.row_classifications, boundary_kmz)
                                
                                kmz_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                                kmz_filename = f"PLT_Zone_Analysis_{kmz_timestamp}.kmz"
                                
                                st.download_button(
                                    label="🗺️ Download Zone KMZ",
                                    data=kmz_buffer,
                                    file_name=kmz_filename,
                                    mime="application/vnd.google-earth.kmz",
                                    help="Download KMZ file with colored polygons for weak (orange) and strong (blue) zones"
                                )
                            except Exception as e:
                                st.error(f"Error creating KMZ: {str(e)}")
                                st.info("KMZ export requires scipy, scikit-learn, geopy, shapely, and alphashape. Install with: pip install scipy scikit-learn geopy shapely alphashape")
                        else:
                            st.info("🗺️ Classify some PLTs as Weak or Strong zones to enable KMZ export")
                else:
                    st.info("No data available for statistical analysis with selected parameters.")
            else:
                st.info("Please select parameters for statistical analysis.")
        else:
            st.info("No PLT test data available for interactive analysis. Upload files with PLT test results to use this feature.")

else:
    # Instructions when no files are uploaded
    st.info("👆 Please upload all required files using the sidebar to begin analysis")
    
    st.markdown("""
    ### 📋 Required Files:
    
    1. **Coordinate Input** - Choose one:
       - **Excel File** with boring coordinates and separate `PLT_Points` and `TP_Points` sheets
       - **KMZ File** with placemarks for borings (B-XX), PLTs (PLT-XX), and test pits (TP-XX)
    
    2. **Boring Logs CSV File** - Contains boring log data with soil layers
    
    3. **PLT Test Data Excel File** - Contains pile load test results
    
    ### 🔧 Features:
    - **KMZ Input Support** - Upload KMZ files directly for coordinates
    - Interactive map with all investigation points
    - Proximity analysis between PLTs and investigations
    - Detailed popups with test data
    - Configurable analysis distance
    - Visual proximity connections
    - **Excel export** with comprehensive analysis reports
    - **KMZ Zone Export** - Download colored polygons for weak/strong zones
    
    ### 📊 Excel Report Includes:
    - **Summary Sheet**: Key metrics and analysis parameters
    - **Detailed Analysis**: Complete proximity data for each PLT
    - **Coverage Analysis**: PLTs with/without nearby investigations
    - **Coordinate Listings**: All boring, PLT, and test pit locations
    - **Recommendations**: Suggested additional investigations
    """)

# Footer
st.markdown("---")
st.markdown("*Geotechnical Site Analysis Tool - Built with Streamlit*")
