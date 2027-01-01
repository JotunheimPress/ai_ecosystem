# Frontend install 4 — ComfyUI models

[Wiki home](README.md) · [Installing the frontends](installing-the-frontends.md)

Two things wait on a diffusion checkpoint: Iguana Studio's renders, and npc_maker's
portraits. The dashboard's **Image and audio** screen installs them — it browses Civitai and
HuggingFace, downloads into `~/jotunheimPress/ComfyUI/models/` and verifies, so nothing is
placed by hand.

## The screen

Infrastructure → **Image and audio**. It lists what is installed, says how much is in
`ComfyUI/models`, and has two tabs: **Find on Civitai** and **Find on HuggingFace**.

## A checkpoint from HuggingFace

Find on HuggingFace → search a repo id or a name (the box suggests shapes: "Comfy-Org/flux,
sdxl vae, wan 2.2, a repo id…"), pick a repository, and its files appear with where each
would go:

![The Find on HuggingFace dialog with search results for stable-diffusion-xl-base-1.0](images/install-models-hf-search.png)

![The repo pane: files, where each goes, and the Save into kind selector](images/install-models-hf-files.png)

The dialog knows ComfyUI's folders: a checkpoint file shows **Checkpoint (guess)**, a LoRA
shows **LoRA (guess)**, and files that are part of a diffusers pipeline dump show **can't
use — see note**. The **Save into** selector overrides the guess. Pick the file, press
**Download**, confirm:

> Download sd_xl_base_1.0.safetensors (6.5 GB) from
> stabilityai/stable-diffusion-xl-base-1.0 into ComfyUI's Checkpoint folder?

A progress bar runs across the top of the screen — speed and time left included — and the
file lands in `ComfyUI/models/checkpoints/` when it completes. The SD 1.5-class checkpoint
the stack's docs start with (`absolutereality_v181`) is on Civitai instead:

![The Find on Civitai dialog with AbsoluteReality as the top result](images/install-models-civitai.png)

Civitai works the same way: pick a model, its versions list with file and size, pick the
file, **Download**, confirm:

> Download AbsoluteReality_1.8.1_pruned.safetensors (2.0 GB) — v1.8.1, SD 1.5 — into
> ComfyUI's Checkpoints?

## The one exception so far: ControlNets

The **Save into** list is Checkpoint, LoRA, VAE, Diffusion model, Text encoder — there is
no ControlNet kind yet, and a repo whose weights file has the generic diffusers name is
refused outright ("generic name (diffusion_pytorch_model.safetensors) — it would collide;
get it from the model page"). The way through, for xinsir's canny SDXL control-net:

1. In Find on HuggingFace, open `xinsir/controlnet-canny-sdxl-1.0` and download the
   uniquely-named `diffusion_pytorch_model_V2.safetensors` (it saves into checkpoints).
2. Move it where ComfyUI's ControlNetLoader reads, and give it a name worth seeing in a
   model picker:

```console
$ mv ~/jotunheimPress/ComfyUI/models/checkpoints/diffusion_pytorch_model_V2.safetensors \
     ~/jotunheimPress/ComfyUI/models/controlnet/control-canny-sdxl-fp16.safetensors
```

3. `stack restart comfyui` (the launcher recreates the container), and the screen's
   Installed table shows all three:

```console
$ stack status
  …
  image and sound   [up]  comfyui-local:8188
```

```console
checkpoints: ['AbsoluteReality_1.8.1_pruned.safetensors', 'sd_xl_base_1.0.safetensors']
controlnets: ['control-canny-sdxl-fp16.safetensors']
```

Iguana's model picker and npc_maker's portrait button have weights to load from here on.

## If you already have the weights on another machine

Copying works too and skips the download: the files go in
`~/jotunheimPress/ComfyUI/models/{checkpoints,controlnet,loras}/`, which is the exact mount
the comfyui container reads as `/data/models` — a restart later, same verification. Compare
byte sizes (`ls -l` both sides) so "copied" means verified. The machine this guide was
written on got its first set that way, then replaced them through the dialogs above so the
guide could show the real flow.

---

Back to: [the frontends](installing-frontends-apps.md). Cantinero, the last of the six, is
alpha and rides last: [part 2](installing-frontends-apps.md#cantinero-alpha).
