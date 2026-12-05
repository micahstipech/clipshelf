# Clip Shelf

<p align="center">
  <a href="https://github.com/micahstipech/clipshelf/releases/latest/download/ClipShelf-Setup.exe">
    <img src="https://img.shields.io/badge/Download-Clip%20Shelf%20for%20Windows-ff5a1f?style=for-the-badge&logo=windows&logoColor=white" alt="Download Clip Shelf for Windows" height="48">
  </a>
  <br>
  <sub>Windows 10/11 (64-bit) &middot; installs to Program Files &middot;
  <a href="https://github.com/micahstipech/clipshelf/releases">all versions</a></sub>
</p>

A simple, dark-mode Windows app for downloading videos or audio from **YouTube, Instagram
and TikTok**. It's a friendly window around [yt-dlp](https://github.com/yt-dlp/yt-dlp), so
you don't have to use the command line.

## How it works

1. **Paste a link.** The app shows the video's title, channel, description and thumbnail,
   so you can check it's the right one. Click **Next**.
2. **Pick a format.**
   - **Video**: MP4 (default, plays everywhere), MKV, WebM or MOV. Then pick a
     resolution: Best, 4K, 1440p, 1080p, 720p, 480p or 360p. Sizes the video doesn't
     have are greyed out.
   - **Audio only**: WAV (default, uncompressed), MP3 (320/256/192/128 kbps) or AAC
     (.m4a). MP3 and AAC get the video's thumbnail as cover art.
3. **Click Download** and choose where to save it. A progress bar shows speed and time
   left. Afterwards you can open the file or show it in its folder.

**Batch download** (top right, or Ctrl+B): paste lots of links, one per line. It skips
the preview and goes straight to the format choice. Pick a folder and the downloads run
in the background, two at a time (changeable in Settings). The **Downloads** button
shows their progress, and failed ones can be retried. YouTube playlist links download the
whole playlist.

## Install

Run `ClipShelf-Setup.exe`. It installs into `C:\Program Files\Clip Shelf` with a Start menu
shortcut and an optional desktop shortcut. Windows SmartScreen may warn because the
installer isn't code-signed: click **More info → Run anyway**.

On first launch the app downloads its free helper tools, once (about 250 MB), from
their official GitHub releases: yt-dlp, FFmpeg and Deno. yt-dlp updates itself daily.

## If something doesn't download

- **Instagram**, private or age-restricted videos, or YouTube's "confirm you're not a bot":
  open **Settings → Use my browser's login** and pick the browser you're logged in with.
  Close Chrome/Edge before downloading, because they lock their login data while open.
- Sites change often: **Settings → Update download tools** fixes most other errors.

Settings and tools live in `%LOCALAPPDATA%\ClipShelf`. Nothing is sent anywhere except to
the site you're downloading from. Please only download videos you have the right to.

## Building

Plain Python 3.12 + Tkinter + Pillow. To run from source (needs `yt-dlp`, `ffmpeg` and
`deno` or `node` on PATH):

```
pip install -r requirements.txt
python -m clipshelf
```

To build the Windows installer on Linux:

```
sudo apt install msitools gcc-mingw-w64-x86-64 nsis zip
./packaging/build_windows.sh      # -> dist/ClipShelf-Setup.exe + portable zip
```

```
clipshelf/
  app.py      window and pages: link → format → progress, downloads list, batch and settings
  widgets.py  dark theme, rounded buttons, option chips, progress bars
  media.py    reads a link's info, builds the yt-dlp command, reads its progress
  jobs.py     background download queue
  tools.py    fetches and updates yt-dlp, FFmpeg and Deno
```
