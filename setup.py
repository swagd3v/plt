"""
Setup script for the Geotechnical Site Analysis Tool
Run this to install all required dependencies
"""

import subprocess
import sys

def install_requirements():
    """Install all required packages"""
    print("Installing required packages...")
    
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", "requirements.txt"])
        print("✅ All packages installed successfully!")
        print("\nTo run the application:")
        print("streamlit run streamlit_app.py")
        
    except subprocess.CalledProcessError as e:
        print(f"❌ Error installing packages: {e}")
        print("Please try installing manually:")
        print("pip install streamlit pandas folium streamlit-folium numpy openpyxl xlrd")

if __name__ == "__main__":
    install_requirements()
