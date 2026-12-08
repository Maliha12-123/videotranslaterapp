import os
import tempfile
from pathlib import Path

import streamlit as st
from groq import Groq

import translator as tr

st.set_page_config(page_title="Video Translator", page_icon="🎬")
st.title("🎬 Video Translator")
st.write("Upload a video, choose a language, and get it back dubbed with subtitles.")


def get_api_key():
    try:
        return st.secrets["GROQ_API_KEY"]
    except Exception:
        return os.getenv("GROQ_API_KEY", "")


api_key = get_api_key() or st.sidebar.text_input("Groq API key", type="password")

video = st.file_uploader("Your video (up to 5 minutes)", type=["mp4", "mov", "m4v"])
language = st.selectbox("Translate into", list(tr.LANGUAGES), index=1)
voice = st.radio("Voice", ["Female", "Male"], horizontal=True)
keep_background = st.checkbox("Keep original audio quietly in the background")

if st.button("Translate video", type="primary", disabled=video is None):
    st.session_state.pop("result", None)
    st.session_state.pop("content", None)
    if not api_key:
        st.error("Add your Groq API key in the sidebar or in the app secrets.")
        st.stop()
    try:
        client = Groq(api_key=api_key, max_retries=5)
        with tempfile.TemporaryDirectory() as tmp, st.status("Working...") as status:
            source = Path(tmp) / ("input" + Path(video.name).suffix.lower())
            source.write_bytes(video.getvalue())
            st.session_state.result = tr.translate_video(
                client, source, language, voice, keep_background,
                Path(tmp), progress=status.write)
            status.update(label="Done!", state="complete")
    except Exception as error:
        st.error(f"Something went wrong: {error}")

result = st.session_state.get("result")
if result:
    st.success(f"Detected language: {result['detected'].title()}")
    st.video(result["video"])
    left, right = st.columns(2)
    left.download_button("Download video", result["video"], "translated.mp4", "video/mp4")
    right.download_button("Download subtitles", result["srt"], "subtitles.srt", "text/plain")

    st.subheader("Social media content")
    platform = st.selectbox("Platform", ["Instagram", "TikTok", "YouTube", "LinkedIn"])
    if st.button("Generate title, caption and hashtags"):
        try:
            client = Groq(api_key=api_key, max_retries=5)
            st.session_state.content = tr.generate_content(
                client, result["text"], result["language"], platform)
        except Exception as error:
            st.error(f"Something went wrong: {error}")
    if "content" in st.session_state:
        st.markdown(st.session_state.content)
