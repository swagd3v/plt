import pandas as pd
import folium

# Load the data
coords_df = pd.read_excel("placemark_coordinates (32).xlsx")      # Boring coordinates
plt_df = pd.read_excel("placemark_coordinates (32).xlsx", sheet_name="PLT_Points")  # PLT coordinates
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
            
            # Format the values
            if pd.notna(max_vertical_load) and max_vertical_load != 'N/A':
                max_vertical_load = f"{float(max_vertical_load):,.0f} lb"
            if pd.notna(max_vertical_displacement) and max_vertical_displacement != 'N/A':
                max_vertical_displacement = f"{float(max_vertical_displacement):.2f} in"
            if pd.notna(max_compression_load) and max_compression_load != 'N/A':
                max_compression_load = f"{float(max_compression_load):,.0f} lb"
            if pd.notna(max_compression_displacement) and max_compression_displacement != 'N/A':
                max_compression_displacement = f"{float(max_compression_displacement):.2f} in"
            
            popup_text += f"""
            <b>{test_id}:</b><br>
            <table style='font-size:11px; border-collapse:collapse; margin:5px 0;'>
            <tr style='background:#f0f0f0;'><th style='padding:2px; border:1px solid #ccc;'>Parameter</th><th style='padding:2px; border:1px solid #ccc;'>Value</th></tr>
            <tr><td style='padding:2px; border:1px solid #ccc;'>Max Vertical Load</td><td style='padding:2px; border:1px solid #ccc;'>{max_vertical_load}</td></tr>
            <tr><td style='padding:2px; border:1px solid #ccc;'>Max Vertical Displacement</td><td style='padding:2px; border:1px solid #ccc;'>{max_vertical_displacement}</td></tr>
            <tr><td style='padding:2px; border:1px solid #ccc;'>Max Compression Load</td><td style='padding:2px; border:1px solid #ccc;'>{max_compression_load}</td></tr>
            <tr><td style='padding:2px; border:1px solid #ccc;'>Max Compression Displacement</td><td style='padding:2px; border:1px solid #ccc;'>{max_compression_displacement}</td></tr>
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

# Save and view the map
m.save("boring_map.html")
print("✅ Map saved as boring_map.html")
