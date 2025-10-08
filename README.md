# 🗺️ Geotechnical Site Analysis Tool

A web-based application for analyzing geotechnical investigation data, creating interactive maps, and performing proximity analysis between PLT (Pile Load Test) locations and boring/test pit investigations.

## 🚀 Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

Or run the setup script:
```bash
python setup.py
```

### 2. Run the Application
```bash
streamlit run streamlit_app.py
```

The application will open in your web browser at `http://localhost:8501`

## 📁 Required Data Files

Upload these files through the web interface:

### 1. Coordinates Excel File
- **Main sheet**: Boring coordinates with columns like "Boring No.", "WGS 84", "Unnamed: 2"
- **PLT_Points sheet**: PLT coordinates with "Pile ID", "WGS 84", "Unnamed: 2"
- **TP_Points sheet**: Test pit coordinates with "Test Pit No.", "WGS 84", "Unnamed: 2"

### 2. Boring Logs CSV File
Contains boring log data with columns:
- PointID (matches "Boring No." from coordinates)
- Top of Layer, Bottom of Layer
- USCS_Name (soil classification)
- N (SPT N-value)
- Moisture_Content
- Blows 1st, Blows 2nd, Blows 3rd

### 3. PLT Test Data Excel File
Excel file with PLT test results:
- Headers in row 6
- Data starting from row 7
- "Pile ID" column
- Test result columns (loads, displacements, etc.)

## 🔧 Features

- **Interactive Map**: View all investigation points on a map
- **Proximity Analysis**: Find PLTs within specified distance of investigations
- **Detailed Popups**: Click markers to see detailed test data
- **Visual Connections**: Lines show proximity relationships
- **Configurable Distance**: Adjust proximity analysis distance
- **Data Summary**: Overview of all uploaded data

## 🎯 Map Legend

- 🔵 **Blue markers**: Boring locations
- 🟢 **Green markers**: PLT locations  
- 🟠 **Orange markers**: Test pit locations
- **Blue lines**: PLT to boring proximity
- **Orange lines**: PLT to test pit proximity

## 📊 Analysis Output

The tool provides:
- Total count of PLTs analyzed
- PLTs with nearby investigations (within specified distance)
- PLTs without nearby investigations
- Detailed distance measurements
- Interactive map visualization

## 🛠️ Technical Requirements

- Python 3.7+
- Streamlit
- Pandas
- Folium
- NumPy
- OpenPyXL (for Excel file support)

## 📝 Usage Tips

1. **File Formats**: Ensure your Excel files have the correct sheet names and column headers
2. **Coordinates**: Use decimal degrees format for latitude/longitude
3. **Distance**: Adjust the proximity distance slider based on your project requirements
4. **Data Quality**: Clean your data before upload for best results

## 🔍 Troubleshooting

**Common Issues:**
- **No data displayed**: Check column names match expected format
- **Map not centering**: Verify coordinate data is in decimal degrees
- **Missing PLT data**: Ensure PLT test file has headers in row 6, data in row 7+

## 📧 Support

For issues or questions, please check your data format against the requirements above.

