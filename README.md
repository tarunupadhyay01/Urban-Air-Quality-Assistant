# Urban Air Quality Assistant

A web app that shows live air quality for any city and gives AI-powered, practical health advice.

**Live demo:** https://urban-air-quality-assistant-1.onrender.com

## Features
- Live US AQI with a colour-coded category and health advice
- Pollutant details: PM2.5, PM10, NO₂, Ozone, CO
- AI assistant (Google Gemini) that answers questions using the city's AQI data and the user's household profile
- Supports English and Hindi/Hinglish questions
- Input validation, error handling and a `/health` endpoint
- Unit tests (pytest) with mocked external APIs

## Tech stack
Python, Flask, Open-Meteo Air Quality API, Google Gemini API, HTML/CSS/JavaScript, Gunicorn, Render

## Run locally
```bash
pip install -r requirements.txt
export GEMINI_API_KEY=your_key_here   # Windows: set GEMINI_API_KEY=your_key_here
python app.py
# open http://127.0.0.1:5000
```

## Run tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q
```
Tests mock the Open-Meteo and Gemini APIs, so no internet or API key is needed.

## API
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/aqi?city=Meerut` | Live AQI and pollutants for a city |
| POST | `/api/assistant` | AI advice: `{question, aqi, profile}` |
| GET | `/health` | Health check |

## Project structure
```
app.py               Flask server and API
templates/index.html Frontend
test/test_app.py     Unit tests
requirements.txt     Dependencies
requirements-dev.txt Test dependencies
```

## Note
Air-quality data is modelled and may differ from local monitoring stations. The assistant gives general guidance, not medical advice.
