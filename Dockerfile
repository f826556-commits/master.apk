FROM python:3.11-slim

# Java (default-jre-headless) और Android Build Tools (apksigner, zipalign) इंस्टॉल करें
RUN apt-get update && apt-get install -y --no-install-recommends \
    default-jre-headless \
    apksigner \
    zipalign \
    && rm -rf /var/lib/apt/lists/*

# Java की RAM लिमिट 256MB सेट करें ताकि 512MB Render क्रैश न हो
ENV JAVA_TOOL_OPTIONS="-Xmx256m"

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# APK साइन करने के लिए एक स्थायी Keystore जनरेट करें
RUN keytool -genkey -v -keystore /app/release.keystore \
    -alias web2apk -keyalg RSA -keysize 2048 -validity 10000 \
    -storepass android123 -keypass android123 \
    -dname "CN=Web2APK, OU=Dev, O=AppBuilder, L=India, S=UP, C=IN"

COPY . .

EXPOSE 10000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "10000"]
