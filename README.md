# AI-Powered 3D Architectural Synthesizer

Turn a floor plan or architectural description into an editable 3D scene. The app builds a structured scene graph, generates 3D geometry and PBR materials, and provides a browser-based editor with 2D, 3D, Gaussian splat, and WebXR views.

## Features

- Create a scene from a text prompt or a floor-plan image, PDF, or DXF file.
- Use the local OpenCV and spatial-layout pipeline, or configure supported AI providers.
- Edit rooms and furniture, including room dimensions, room layout, and object size and placement.
- Work with the scene in the 2D floor-plan editor and the 3D viewport.
- Export GLB, glTF, OBJ, mesh PLY, Gaussian splat PLY, and scene-graph JSON files.
- View and manage sample plans provided in `samples/`.

## Requirements

- Windows, macOS, or Linux
- Python 3.11
- A modern browser for the web editor
- Optional API credentials for remote AI or 3D asset providers

## Install

From the project directory, create and activate a virtual environment, then install the app:

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

If PowerShell blocks activation, run the commands directly with `\.venv\Scripts\python.exe` instead of activating the environment.

### macOS or Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## Configure API providers (optional)

Copy the example settings file and add credentials only to `.env`:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set only the providers you plan to use. The app can use its local parsing and geometry pipeline without remote API credentials. Available settings include Gemini, OpenAI, Hugging Face, Tripo, and Meshy credentials, plus model and server options.

**Never put real API keys or access tokens in `.env.example` or commit `.env`.** The repository ignores `.env`, the virtual environment, and generated `outputs/` files.

## Run

Start the local web app from the project directory:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). If port 8000 is already in use, choose another port, such as `--port 8001`, and open that port in your browser.

Interactive API documentation is available at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

## Use the editor

1. Choose a sample, enter a text description, or upload a floor plan.
2. Generate the scene and inspect it in the 2D plan or 3D view.
3. Select rooms or furniture to edit their properties and placement.
4. Use the Scene Graph and room controls to organize the layout.
5. Download the available scene exports from the app.

WebXR availability depends on a compatible browser and headset. `localhost` is suitable for local development.

## Run checks

```powershell
python -m pytest
```

## Project structure

```text
app/
  adapters/       Optional AI and external 3D provider integrations
  pipeline/       Layout parsing, scene construction, materials, and exports
  schemas/        Scene graph and result models
web/              Browser interface and 2D/3D viewer
samples/          Example floor-plan inputs
outputs/          Generated files (created locally; not committed)
```