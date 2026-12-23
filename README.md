# KhmerDub Studio — កម្មវិធីបញ្ចូលសំឡេងភាពយន្តខ្មែរ

Desktop application for **Khmer movie dubbing & content creation** with character voice separation, free AI Khmer TTS presets, auto-transcription & translation, logo watermark, and video effects.

## Features / មុខងារសំខាន់ៗ

1. **បែងចែកសំឡេងតាមតួអង្គ (Character Voice Separation)**: Create unlimited characters (Hero, Heroine, Narrator, Villain, Child, Elder, etc.), assign custom colors, and auto-assign or bulk-assign dialogue lines.
2. **សំឡេងច្រើនប្រភេទ (Many Voice Types)**: Built on free Microsoft Edge Khmer Neural Voices (`km-KH-PisethNeural`, `km-KH-SreymomNeural`) expanded into **13 character presets** with pitch shifting, speed control, and audio FX (`Studio Broadcast`, `Deep Cinema Bass`, `Hall Echo`, `Radio/Phone`, `Warm`, `Bright`), plus support for uploading custom human voice recordings per line.
3. **កែសម្រួលអត្ថបទ និងសំឡេងងាយស្រួល (Easy Script & Audio Editing)**: Click any line to jump the video preview, edit timestamps and Khmer text inline, live preview dubbed audio while playing video, auto-fit speech speed to scene duration, find & replace, and import/export `.srt` / `.vtt`.
4. **បន្ថែម Logo និង Effect ក្នុងវីដេអូ (Logo & Video Effects)**: Upload PNG/SVG logo watermark with live position/size/opacity/margin preview, apply cinematic color presets (`Cinematic Warm`, `Action Thriller`, `Vivid Drama`, `Vintage Film`, `Noir B&W`), Vignette, Mirror Flip, Fade In/Out, and optional burned-in Khmer subtitles.
5. **សន្សំពេលវេលា (Time-Saving Auto Pipeline)**: One-click **Auto-Transcribe (`faster-whisper`) + Auto-Translate to Khmer + Auto-Duck Original Movie Audio**.

## Requirements / តម្រូវការមុនពេលប្រើ

- **Python 3.10+**
- **FFmpeg** (must be installed and available on `PATH`)
- **Node.js 18+** (for the Electron desktop window)

## Quick Start

### Windows
Double-click `start.bat` (or run in Command Prompt):
```bat
start.bat
```

### macOS / Linux
```bash
chmod +x start.sh
./start.sh
```

### Packaging Desktop Installers
```bash
npm install
npm run build:win    # Windows .exe installer & portable
npm run build:mac    # macOS .dmg
npm run build:linux  # Linux .AppImage
```
