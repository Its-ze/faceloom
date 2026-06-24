# FaceLoom

FaceLoom is a local photo triage app for finding, correlating, clustering, and sorting faces across large image folders.

It uses OpenCV YuNet for face detection and OpenCV SFace embeddings for local face correlation. Photos stay on your machine unless you explicitly copy/export them somewhere.

## Features

- Detects all faces in JPG, PNG, WebP, BMP, and TIFF images.
- Groups likely matching faces into identity clusters.
- Scores faces by sharpness, exposure, contrast, and usable face size.
- Sorts clusters by count, image quality, or similarity.
- Exports selected clusters into organized folders without deleting originals.
- Checks GitHub Releases for newer versions from inside the app.
- Applies release ZIP updates in place on Windows.

## Quick Start

```powershell
.\Start-FaceLoom.ps1
```

The launcher creates a local `.venv`, installs dependencies, starts FaceLoom at `http://127.0.0.1:8766/`, and opens your browser.

To keep the server in the terminal without opening a browser:

```powershell
.\Start-FaceLoom.ps1 -NoOpen
```

## Model Downloads

FaceLoom does not commit the OpenCV model binaries into the repo. The app downloads them into `models/` on first scan. You can also fetch them explicitly:

```powershell
.\scripts\download-models.ps1
```

## Release Package

```powershell
.\scripts\build-release.ps1
```

That writes:

- `dist\faceloom-v<version>.zip`
- `dist\faceloom-windows-latest.zip`
- `dist\checksums.txt`

## Privacy

FaceLoom runs locally. It does not upload images, embeddings, thumbnails, or scan results. GitHub network calls are limited to model downloads and update checks unless you publish releases yourself.

## Development

```powershell
python -m compileall faceloom faceloom.py
.\scripts\verify.ps1
```

## License

MIT
