import os
import json
import uuid
import shutil
import zipfile
import asyncio
import subprocess
from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

app = FastAPI()

# Render 512MB RAM सुरक्षा: एक समय में केवल 1 ही APK पैक होगा
build_lock = asyncio.Lock()

MASTER_APK = "master.apk"
KEYSTORE_PATH = "/app/release.keystore"
TEMP_DIR = "/tmp/apk_builds"
os.makedirs(TEMP_DIR, exist_ok=True)

# 1. वेबसाइट का होमपेज सर्व करें
@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return f.read()

# 2. Render Sleep Mode से बचने के लिए पिंग एंडपॉइंट
@app.get("/ping")
async def ping():
    return {"status": "awake"}

# 3. टेम्पररी फ़ाइलें साफ़ करने का फंक्शन
def cleanup_job(job_dir: str):
    shutil.rmtree(job_dir, ignore_errors=True)

# 4. आइकन को सही साइज़ (PNG) में बदलने का फंक्शन
def process_icon(upload_file: UploadFile, output_path: str):
    img = Image.open(upload_file.file).convert("RGBA")
    img = img.resize((512, 512), Image.Resampling.LANCZOS)
    img.save(output_path, "PNG")

# 5. मुख्य APK बिल्ड API
@app.post("/api/build-apk")
async def build_apk(
    background_tasks: BackgroundTasks,
    app_name: str = Form(...),
    mode: str = Form(...),              # "url" या "local"
    target_url: str = Form(""),
    html_code: str = Form(""),
    status_mode: str = Form("auto"),    # "auto" या "custom"
    status_color: str = Form("#FFFFFF"),
    nav_color: str = Form("#FFFFFF"),
    icon: UploadFile = File(None)
):
    if not os.path.exists(MASTER_APK):
        raise HTTPException(status_code=500, detail="Server पर master.apk नहीं मिला!")

    job_id = str(uuid.uuid4())[:8]
    job_dir = os.path.join(TEMP_DIR, job_id)
    os.makedirs(job_dir, exist_ok=True)

    raw_apk = os.path.join(job_dir, "raw.apk")
    aligned_apk = os.path.join(job_dir, "aligned.apk")
    final_apk = os.path.join(job_dir, f"{app_name.strip().replace(' ', '_')}.apk")

    try:
        async with build_lock:
            # नया config.json तैयार करें
            config_data = {
                "appName": app_name.strip(),
                "mode": mode,
                "targetUrl": target_url.strip(),
                "statusBarMode": status_mode,
                "customStatusBarColor": status_color,
                "customNavBarColor": nav_color,
                "enablePullToRefresh": True,
                "enableFileUpload": True,
                "enableDownloads": True
            }

            custom_icon_path = os.path.join(job_dir, "custom_icon.png")
            has_custom_icon = False
            if icon and icon.filename:
                process_icon(icon, custom_icon_path)
                has_custom_icon = True

            # master.apk से नई APK फ़ाइल बनाएं और अंदर की फाइलें अपडेट करें
            with zipfile.ZipFile(MASTER_APK, 'r') as zin, zipfile.ZipFile(raw_apk, 'w', zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    # पुरानी config या local www फाइलों को स्किप करें ताकि नई लिखी जा सकें
                    if item.filename == "assets/config.json":
                        continue
                    if mode == "local" and item.filename.startswith("assets/www/"):
                        continue
                    # यदि नया आइकन अपलोड हुआ है तो पुराने mipmap ic_launcher को बदलें
                    if has_custom_icon and ("ic_launcher.png" in item.filename or "ic_launcher_round.png" in item.filename):
                        with open(custom_icon_path, "rb") as f_icon:
                            zout.writestr(item.filename, f_icon.read())
                        continue

                    # बाकी सभी मूल APK फाइलों को वैसे ही कॉपी करें
                    zout.writestr(item, zin.read(item.filename))

                # अपडेटेड config.json डालें
                zout.writestr("assets/config.json", json.dumps(config_data, indent=2))

                # यदि यूज़र ने HTML कोड दिया है तो assets/www/index.html डालें
                if mode == "local":
                    zout.writestr("assets/www/index.html", html_code.encode("utf-8"))

            # Step A: Zipalign चलाएं
            subprocess.run(["zipalign", "-f", "-p", "4", raw_apk, aligned_apk], check=True)

            # Step B: apksigner से APK साइन करें
            subprocess.run([
                "apksigner", "sign",
                "--ks", KEYSTORE_PATH,
                "--ks-key-alias", "web2apk",
                "--ks-pass", "pass:android123",
                "--key-pass", "pass:android123",
                "--out", final_apk,
                aligned_apk
            ], check=True)

        # डाउनलोड पूरा होते ही सर्वर की डिस्क से टेम्पररी फोल्डर डिलीट करें
        background_tasks.add_task(cleanup_job, job_dir)

        return FileResponse(
            path=final_apk,
            filename=f"{app_name.strip().replace(' ', '_')}.apk",
            media_type="application/vnd.android.package-archive"
        )

    except Exception as e:
        cleanup_job(job_dir)
        raise HTTPException(status_code=500, detail=f"APK Build Error: {str(e)}")
          
