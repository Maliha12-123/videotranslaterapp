# Video Translator

Upload a video and get it back dubbed in another language, with subtitles and social media captions.
Built with Streamlit, Groq (speech recognition and translation) and Edge TTS (voices).

## Run locally (Python 3.13, FFmpeg installed)

    py -m pip install -r requirements.txt
    py -m streamlit run app.py

Get a free API key at https://console.groq.com/keys and paste it in the sidebar.

## Deploy on Streamlit Community Cloud

Main file: `app.py`. Python: 3.13. Secrets:

    GROQ_API_KEY = "your-key"
