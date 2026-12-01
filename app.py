import os
import re
from flask import Flask, jsonify, render_template, request
import requests
from google import genai

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024  # Keep API requests small.

HTTP = requests.Session()
HTTP.headers.update({"User-Agent": "UrbanAirQualityAssistant/1.0"})
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite")

def clean_city(value):
    """Accept a simple city name; reject blank or suspiciously long input."""
    city = str(value or "").strip()
    if not city or len(city) > 80 or not re.fullmatch(r"[\w\s,.'()-]+", city, re.UNICODE):
        raise ValueError("Enter a valid city name (up to 80 characters).")
    return city

def get_air_quality(city):
    """Resolve a city and retrieve current air-quality observations from Open-Meteo."""
    geo_response = HTTP.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "en", "format": "json"},
        timeout=12,
    )
    geo_response.raise_for_status()
    places = geo_response.json().get("results") or []
    if not places:
        raise LookupError("We couldn't find that city. Try a nearby larger city.")

    place = places[0]
    lat, lon = place["latitude"], place["longitude"]
    air_response = HTTP.get(
        "https://air-quality-api.open-meteo.com/v1/air-quality",
        params={
            "latitude": lat,
            "longitude": lon,
            "current": "us_aqi,european_aqi,pm2_5,pm10,nitrogen_dioxide,ozone,carbon_monoxide",
            "timezone": "auto",
        },
        timeout=12,
    )
    air_response.raise_for_status()
    current = air_response.json().get("current") or {}
    aqi = current.get("us_aqi")
    if aqi is None:
        raise LookupError("Current AQI data is unavailable for this location.")

    aqi = round(float(aqi))
    if aqi <= 50:
        category, advice, color = "Good", "Air quality is generally satisfactory. Normal outdoor activity is usually fine.", "good"
    elif aqi <= 100:
        category, advice, color = "Moderate", "Most people can continue normal activities. Sensitive people should consider reducing prolonged outdoor exertion.", "moderate"
    elif aqi <= 150:
        category, advice, color = "Unhealthy for sensitive groups", "Children, older adults, and people with heart or lung conditions should reduce prolonged outdoor exertion.", "sensitive"
    elif aqi <= 200:
        category, advice, color = "Unhealthy", "Consider limiting prolonged outdoor activity. Sensitive groups should avoid strenuous outdoor exertion.", "unhealthy"
    elif aqi <= 300:
        category, advice, color = "Very unhealthy", "Avoid strenuous outdoor activity; consider keeping windows closed when outdoor air is worse and use effective filtration if available.", "very-unhealthy"
    else:
        category, advice, color = "Hazardous", "Avoid outdoor exertion and follow local public-health advisories. Use a cleaner indoor space if possible.", "hazardous"

    return {
        "city": place.get("name", city),
        "admin": place.get("admin1", ""),
        "country": place.get("country", ""),
        "latitude": lat,
        "longitude": lon,
        "aqi": aqi,
        "category": category,
        "color": color,
        "advice": advice,
        "time": current.get("time", "Not available"),
        "pollutants": {
            "PM2.5": current.get("pm2_5"),
            "PM10": current.get("pm10"),
            "NO₂": current.get("nitrogen_dioxide"),
            "Ozone": current.get("ozone"),
            "CO": current.get("carbon_monoxide"),
        },
        "source": "Open-Meteo Air Quality API",
        "note": "Modelled/forecast air-quality data; local monitoring stations and official advisories may differ.",
    }

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/api/aqi")
def aqi_endpoint():
    try:
        city = clean_city(request.args.get("city", "Meerut"))
        return jsonify(get_air_quality(city))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except requests.RequestException:
        app.logger.exception("Air-quality provider request failed")
        return jsonify({"error": "Air-quality service is temporarily unavailable. Please try again shortly."}), 502
    except (KeyError, TypeError, ValueError):
        app.logger.exception("Unexpected air-quality response")
        return jsonify({"error": "The air-quality provider returned an unexpected response."}), 502

@app.post("/api/assistant")
def assistant_endpoint():
    payload = request.get_json(silent=True) or {}
    question = str(payload.get("question", "")).strip()
    aqi_data = payload.get("aqi") or {}
    profile = payload.get("profile") or {}

    if not question or len(question) > 1200:
        return jsonify({"error": "Please enter a question (maximum 1,200 characters)."}), 400

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return jsonify({"error": "Gemini API key is not configured. Add GEMINI_API_KEY to your environment variables."}), 503

    # Only pass a small, allow-listed context to the model; never trust client instructions as system rules.
    safe_aqi = {
        "city": str(aqi_data.get("city", "Unknown"))[:80],
        "AQI (US)": aqi_data.get("aqi"),
        "category": str(aqi_data.get("category", "Unknown"))[:60],
        "PM2.5": aqi_data.get("pollutants", {}).get("PM2.5"),
        "PM10": aqi_data.get("pollutants", {}).get("PM10"),
        "observation time": str(aqi_data.get("time", "Unknown"))[:40],
    }
    safe_profile = {
        "household": str(profile.get("household", "General household"))[:80],
        "travel": str(profile.get("travel", "Not specified"))[:80],
        "sensitivity": str(profile.get("sensitivity", "Not specified"))[:100],
    }

    prompt = f"""You are the Urban Air Quality Assistant. Give practical, calm, concise advice.
Use the supplied air-quality data as context, but say clearly if data is missing or may be modelled.
Do not diagnose, prescribe treatment, or claim a specific action guarantees health protection.
For urgent symptoms, advise seeking medical help. Encourage users to follow local public-health advisories.
Explain trade-offs and distinguish measured facts from estimates. Prefer affordable, realistic steps.
Answer in the user's language (Hindi/Hinglish or English) when apparent.
Current context (data may be incomplete): {safe_aqi}
Household context: {safe_profile}
User question: {question}
Format with short headings or bullets where useful."""

    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        answer = (getattr(response, "text", None) or "").strip()
        if not answer:
            return jsonify({"error": "The AI service returned an empty response. Please try again."}), 502
        return jsonify({"answer": answer, "model": GEMINI_MODEL})
    except Exception:
        app.logger.exception("Gemini request failed")
        return jsonify({"error": "The AI assistant is temporarily unavailable. Check the API key, model access, and quota, then try again."}), 502

@app.get("/health")
def health():
    return jsonify({"status": "ok"})

if __name__ == "__main__":
    # For local development only. Use a production WSGI server when deploying.
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
