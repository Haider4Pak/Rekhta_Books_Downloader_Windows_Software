import requests
from bs4 import BeautifulSoup
from PIL import Image
from io import BytesIO
import os
import re
from tqdm import tqdm
import img2pdf
import tkinter as tk
from tkinter import messagebox
import threading
try:
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter
    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False

def extract_book_details(url):
    """Fetch and parse HTML to extract book details and title from URL."""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
    }
    response = requests.get(url, headers=headers)
    if response.status_code != 200:
        raise ValueError(f"Failed to fetch page: {response.status_code}")
    
    soup = BeautifulSoup(response.text, 'html.parser')
    scripts = soup.find_all('script')
    
    book_id = None
    pages = []
    page_ids = []
    total_pages = 0
    
    # Extract book title from URL
    title_match = re.search(r'ebooks/([a-z0-9\-]+)', url)
    book_title = title_match.group(1).replace('-', '_') if title_match else 'rekhta_book'
    
    for script in scripts:
        if script.string:
            match = re.search(r"var bookid\s*=\s*'([a-f0-9\-]+)'", script.string)
            if match:
                book_id = match.group(1)
            
            match = re.search(r'var pages\s*=\s*\[(.*?)\];', script.string, re.DOTALL)
            if match:
                pages_str = match.group(1)
                pages = [p.strip().strip('"').strip(',') for p in pages_str.split(',') if p.strip()]
            
            match = re.search(r'var pageIds\s*=\s*\[(.*?)\];', script.string, re.DOTALL)
            if match:
                page_ids_str = match.group(1)
                page_ids = [pid.strip().strip('"').strip(',') for pid in page_ids_str.split(',') if pid.strip()]
            
            match = re.search(r'var totalPageCount\s*=\s*(\d+);', script.string)
            if match:
                total_pages = int(match.group(1))
    
    if not book_id or not pages or not page_ids or total_pages == 0:
        raise ValueError("Could not extract book details from page. Ensure it's a valid Rekhta ebook URL.")
    
    if len(pages) != total_pages or len(page_ids) != total_pages:
        raise ValueError(f"Page lists mismatch: pages={len(pages)}, ids={len(page_ids)}, total={total_pages}")
    
    return book_id, pages, page_ids, total_pages, book_title

def unscramble_page(img_data, sub_tiles, page_width, page_height):
    """Unscramble the image using sub-tiles."""
    img = Image.open(BytesIO(img_data))
    new_img = Image.new('RGB', (page_width, page_height), 'white')
    
    s = 50
    m = 50
    
    for sub in sub_tiles:
        left = sub.get('X1', 0) * (s + 16)
        top = sub.get('Y1', 0) * (s + 16)
        right = left + s
        bottom = top + s
        
        try:
            tile = img.crop((left, top, right, bottom))
        except:
            continue
        
        paste_left = sub.get('X2', 0) * m
        paste_top = sub.get('Y2', 0) * m
        
        try:
            new_img.paste(tile, (paste_left, paste_top))
        except:
            continue
    
    return new_img

def images_to_pdf(image_files, output_pdf):
    """Convert images to a compressed PDF using img2pdf, fallback to reportlab if img2pdf fails."""
    # Validate image files
    valid_images = []
    for img_path in sorted(image_files):
        try:
            with Image.open(img_path) as img:
                img.verify()  # Verify image integrity
            valid_images.append(img_path)
        except Exception as e:
            print(f"Invalid image file {img_path}: {e}")
    
    if not valid_images:
        raise ValueError("No valid image files found for PDF conversion.")
    
    # Try img2pdf first
    try:
        pdf_bytes = img2pdf.convert(valid_images, compression="jpeg", quality=50)
        if pdf_bytes is None:
            raise ValueError("img2pdf.convert returned None")
        with open(output_pdf, "wb") as f:
            f.write(pdf_bytes)
    except Exception as e:
        error_msg = f"img2pdf failed: {str(e)}"
        print(error_msg)
        if REPORTLAB_AVAILABLE:
            print("Falling back to reportlab...")
            try:
                c = canvas.Canvas(output_pdf, pagesize=letter)
                for img_path in valid_images:
                    img = Image.open(img_path)
                    img_width, img_height = img.size
                    scale = min(letter[0] / img_width, letter[1] / img_height)
                    new_width, new_height = img_width * scale, img_height * scale
                    c.drawImage(img_path, 0, letter[1] - new_height, new_width, new_height)
                    c.showPage()
                c.save()
            except Exception as e2:
                raise ValueError(f"reportlab failed: {str(e2)}")
        else:
            raise ValueError(f"{error_msg}. Install reportlab for fallback: pip install reportlab")

def download_and_extract(url, output_dir='Rekhta Books', status_label=None):
    """Download, unscramble, convert to compressed PDF, and clean up."""
    if status_label:
        status_label.config(text="Fetching book details...")
        status_label.update()
    
    try:
        book_id, pages, page_ids, total_pages, book_title = extract_book_details(url)
        
        base_img_url = f'https://ebooksapi.rekhta.org/images/{book_id}/'
        base_api_url = 'https://ebooksapi.rekhta.org/api_getebookpagebyid_websiteapp/?wref=from-site&pgid='
        
        os.makedirs(output_dir, exist_ok=True)
        temp_dir = os.path.join(output_dir, 'temp_images')
        os.makedirs(temp_dir, exist_ok=True)
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        
        image_files = []
        
        for i in tqdm(range(total_pages), desc="Processing pages", disable=not status_label):
            if status_label:
                status_label.config(text=f"Processing page {i+1}/{total_pages}...")
                status_label.update()
            
            page_id = page_ids[i]
            page_file = pages[i]
            
            api_url = base_api_url + page_id
            api_response = requests.get(api_url, headers=headers)
            if api_response.status_code != 200:
                print(f"Failed to fetch JSON for page {i+1}: {api_response.status_code}")
                continue
            
            try:
                data = api_response.json()
            except:
                print(f"Invalid JSON for page {i+1}")
                continue
            
            img_url = base_img_url + page_file
            img_response = requests.get(img_url, headers=headers)
            if img_response.status_code != 200:
                print(f"Failed to download image for page {i+1}: {img_response.status_code}")
                continue
            
            page_width = data.get('PageWidth', 1000)
            page_height = data.get('PageHeight', 1100)
            sub_tiles = data.get('Sub', [])
            
            try:
                unscrambled_img = unscramble_page(img_response.content, sub_tiles, page_width, page_height)
                output_file = os.path.join(temp_dir, f"{i+1:03d}.jpg")
                unscrambled_img.save(output_file, quality=50, optimize=True)
                image_files.append(output_file)
            except Exception as e:
                print(f"Error processing page {i+1}: {e}")
                continue
        
        if not image_files:
            if status_label:
                status_label.config(text="No pages were processed. Check the URL.")
            raise ValueError("No pages were successfully processed.")
        
        pdf_path = os.path.join(output_dir, f"{book_title}.pdf")
        if status_label:
            status_label.config(text=f"Converting {len(image_files)} images to compressed PDF...")
            status_label.update()
        images_to_pdf(image_files, pdf_path)
        
        if status_label:
            status_label.config(text=f"PDF saved to {pdf_path}")
            status_label.update()
        
        if status_label:
            status_label.config(text="Cleaning up temporary image files...")
            status_label.update()
        for img_file in image_files:
            try:
                os.remove(img_file)
            except:
                print(f"Failed to delete {img_file}")
        try:
            os.rmdir(temp_dir)
        except:
            print(f"Failed to delete temporary directory {temp_dir}")
        
        if status_label:
            status_label.config(text=f"Process complete! PDF saved to '{pdf_path}'")
            status_label.update()
            messagebox.showinfo("Success", f"PDF saved to '{pdf_path}'")
    
    except Exception as e:
        error_msg = f"Error: {str(e)}"
        print(error_msg)
        if status_label:
            status_label.config(text=error_msg)
            messagebox.showerror("Error", error_msg)

def start_download():
    """Start the download process in a separate thread."""
    url = url_entry.get().strip()
    if not url:
        messagebox.showerror("Error", "Please paste a valid Rekhta ebook URL.")
        return
    
    status_label.config(text="Starting download...")
    threading.Thread(target=download_and_extract, args=(url, 'Rekhta Books', status_label), daemon=True).start()

# Create GUI
root = tk.Tk()
root.title("Rekhta Ebook Downloader")
root.geometry("600x200")

# URL input
tk.Label(root, text="Paste Rekhta Ebook URL:").pack(pady=10)
url_entry = tk.Entry(root, width=60)
url_entry.pack(pady=5)

# Download button
download_button = tk.Button(root, text="Download and Convert to PDF", command=start_download)
download_button.pack(pady=10)

# Status label
status_label = tk.Label(root, text="Ready", wraplength=500)
status_label.pack(pady=10)

# Run GUI
root.mainloop()