import pandas as pd
import folium
import numpy as np
import math

# Load the data
coords_df = pd.read_excel("placemark_coordinates (32).xlsx")      # Boring coordinates
plt_df = pd.read_excel("placemark_coordinates (32).xlsx", sheet_name="PLT_Points")  # PLT coordinates
tp_df = pd.read_excel("placemark_coordinates (32).xlsx", sheet_name="TP_Points")    # Test pit coordinates
logs_df = pd.read_csv("borings.csv")       # Your boring log data
plt_data_df = pd.read_excel("Banita Solar PLT Master Sheet.xlsm")  # PLT test data

# Merge on Boring ID (different column names in each file)
df = pd.merge(coords_df, logs_df, left_on="Boring No.", right_on="PointID", how="inner")

# Center the map around the average lat/lon
center_lat = df["WGS 84"].mean()
center_lon = df["Unnamed: 2"].mean()

m = folium.Map(location=[center_lat, center_lon], zoom_start=16)

# Add markers for each boring (group by boring to show all layers)
for boring_id in df['Boring No.'].unique():
    boring_data = df[df['Boring No.'] == boring_id]
    
    # Get the coordinates (same for all layers of this boring)
    lat = boring_data.iloc[0]["WGS 84"]
    lon = boring_data.iloc[0]["Unnamed: 2"]
    
    # Build detailed popup with all layers
    popup_text = f"<b>Boring ID:</b> {boring_id}<br><br>"
    popup_text += "<table style='font-size:12px; border-collapse:collapse;'>"
    popup_text += "<tr style='background:#f0f0f0;'><th>Depth (m)</th><th>Soil Type</th><th>SPT N</th><th>Moisture %</th><th>Blows</th></tr>"
    
    for _, row in boring_data.iterrows():
        depth_range = f"{row['Top of Layer']:.1f}-{row['Bottom of Layer']:.1f}"
        soil_type = str(row['USCS_Name'])[:20]  # Truncate long names
        n_value = row['N'] if pd.notna(row['N']) else '-'
        moisture = f"{float(row['Moisture_Content']):.1f}" if pd.notna(row['Moisture_Content']) and str(row['Moisture_Content']).replace('.','').isdigit() else '-'
        
        # Format blow counts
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

# Process PLT test data - the headers are in row 6, data starts from row 7
plt_headers = plt_data_df.iloc[6].tolist()  # Row 6 contains the column headers
plt_test_data = plt_data_df.iloc[7:].copy()  # Data starts from row 7
plt_test_data.columns = plt_headers  # Set the headers as column names
plt_test_data = plt_test_data.dropna(subset=['Pile ID'])  # Remove rows without Pile ID

# Add PLT placemarkers from PLT_Points sheet
plt_clean = plt_df.dropna(subset=['WGS 84', 'Unnamed: 2'])
plt_clean = plt_clean[plt_clean['WGS 84'] != 'Latitude']

# Add PLT markers
for _, plt_row in plt_clean.iterrows():
    plt_id = plt_row['Pile ID']
    lat = plt_row["WGS 84"]
    lon = plt_row["Unnamed: 2"]
    
    # Look for matching PLT test data (handle A/B variants)
    plt_test_matches = plt_test_data[plt_test_data['Pile ID'].str.startswith(str(plt_id), na=False)]
    
    if not plt_test_matches.empty:
        # Create detailed popup with PLT test data
        popup_text = f"""
        <b>PLT Location:</b> {plt_id}<br>
        <b>Coordinates:</b> {lat:.6f}, {lon:.6f}<br><br>
        <b>PLT Test Results:</b><br>
        """
        
        # Add data for each test variant (A, B, etc.)
        for _, test_data in plt_test_matches.iterrows():
            test_id = test_data['Pile ID']
            if test_id == 'Pile ID':  # Skip duplicate header
                continue
                
            # Extract the specific values requested
            max_vertical_load = test_data.get('Max. Vertical Load (lb)', 'N/A')
            max_vertical_displacement = test_data.get(' Max. Vertical Displacement (in)', 'N/A')  # Note the space
            max_compression_load = test_data.get('Max. Compression Load (lb)', 'N/A')
            max_compression_displacement = test_data.get('Max. Compression Displacement (in.)', 'N/A')
            # Lateral load data - using column positions based on Excel structure
            # Gauge 1: columns I-K (positions 8-10), Gauge 2: columns L-N (positions 11-13)
            try:
                max_lateral_load_g1 = test_data.iloc[8] if len(test_data) > 8 else 'N/A'  # Column I
                max_lateral_displacement_g1 = test_data.iloc[9] if len(test_data) > 9 else 'N/A'  # Column J
                max_lateral_load_g2 = test_data.iloc[11] if len(test_data) > 11 else 'N/A'  # Column L  
                max_lateral_displacement_g2 = test_data.iloc[12] if len(test_data) > 12 else 'N/A'  # Column M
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
        # No test data found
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

# Clean and process test pit data
tp_clean = tp_df.dropna(subset=['WGS 84', 'Unnamed: 2'])
tp_clean = tp_clean[tp_clean['WGS 84'] != 'Latitude']

# Add test pit markers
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

# Function to calculate distance between two points using Haversine formula
def calculate_distance_feet(lat1, lon1, lat2, lon2):
    """Calculate distance between two points in feet using Haversine formula"""
    # Convert latitude and longitude from degrees to radians
    lat1, lon1, lat2, lon2 = map(math.radians, [lat1, lon1, lat2, lon2])
    
    # Haversine formula
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat/2)**2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon/2)**2
    c = 2 * math.asin(math.sqrt(a))
    
    # Radius of earth in meters
    r = 6371000
    distance_meters = c * r
    distance_feet = distance_meters * 3.28084  # Convert meters to feet
    return distance_feet

# Proximity Analysis: Find PLTs within 100 feet of borings or test pits
print("\n🔍 PROXIMITY ANALYSIS RESULTS:")
print("=" * 50)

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
        if distance <= 100:
            nearby_borings.append((boring_id, distance))
    
    # Check distance to all test pits
    for _, tp_row in tp_clean.iterrows():
        tp_id = tp_row['Test Pit No.']
        tp_lat = tp_row["WGS 84"]
        tp_lon = tp_row["Unnamed: 2"]
        
        distance = calculate_distance_feet(plt_lat, plt_lon, tp_lat, tp_lon)
        if distance <= 100:
            nearby_test_pits.append((tp_id, distance))
    
    # Store results
    plt_proximity_results.append({
        'PLT_ID': plt_id,
        'Nearby_Borings': nearby_borings,
        'Nearby_Test_Pits': nearby_test_pits,
        'Has_Nearby_Investigation': len(nearby_borings) > 0 or len(nearby_test_pits) > 0
    })

# Print summary results
covered_plts = [r for r in plt_proximity_results if r['Has_Nearby_Investigation']]
uncovered_plts = [r for r in plt_proximity_results if not r['Has_Nearby_Investigation']]

print(f"📊 SUMMARY:")
print(f"   Total PLTs analyzed: {len(plt_proximity_results)}")
print(f"   PLTs with nearby investigations (≤100 ft): {len(covered_plts)}")
print(f"   PLTs without nearby investigations: {len(uncovered_plts)}")

print(f"\n✅ PLTs WITH NEARBY INVESTIGATIONS ({len(covered_plts)}):")
for result in covered_plts:
    print(f"   {result['PLT_ID']}:")
    if result['Nearby_Borings']:
        for boring_id, dist in result['Nearby_Borings']:
            print(f"      - Boring {boring_id}: {dist:.1f} ft")
    if result['Nearby_Test_Pits']:
        for tp_id, dist in result['Nearby_Test_Pits']:
            print(f"      - Test Pit {tp_id}: {dist:.1f} ft")

if uncovered_plts:
    print(f"\n❌ PLTs WITHOUT NEARBY INVESTIGATIONS ({len(uncovered_plts)}):")
    for result in uncovered_plts:
        print(f"   {result['PLT_ID']}")

# Add proximity lines to the map for visualization
print(f"\n🗺️  Adding proximity visualization to map...")

# Add lines connecting PLTs to nearby investigations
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

# Save and view the map
m.save("boring_map.html")
print("✅ Map saved as boring_map.html")
