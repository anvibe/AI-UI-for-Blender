# AI UI for Blender

A calm, minimal workspace for Blender, with an AI chat that works on your open scene.

It uses the [Claude Code](https://code.claude.com/docs) or [Codex](https://developers.openai.com/codex) already installed on your computer. Your normal Blender stays one click away.

<p align="center">
  <img src="media/ai-ui-for-blender.webp" width="480" alt="AI UI for Blender: switching from standard Blender, selecting a robot with one click, and asking the chat for a cozy night">
</p>
<p align="center"><sub>Real screen captures. The chat request is sped up: it took under two minutes. <a href="https://github.com/anvibe/AI-UI-for-Blender/raw/main/media/ai-ui-for-blender.mp4">Download the video with sound</a></sub></p>

## What it does

- **More space for your scene.** A large 3D view, a small toolbar and a chat.
- **Ask for a change.** The chat reads your open scene and changes it. Each change is one undo step.
- **One click, the whole character.** Click to select a character with everything attached to it. Double-click for a single part.
- **Show what you mean.** Add reference images to your message, or point at something in the scene to bring it into the chat.
- **Choose the model.** Switch between Claude and Codex models at the top of the chat.
- **Keep writing.** Messages you send while the AI is working wait in the chat and go out one by one.
- **Look through a camera.** Click a camera in the Objects list to see through it. Orbit to come back out.
- **Play your animation.** Turn on the play bar from the toolbar to play, pause and move through it. Ask the chat when you need keyframes.
- **Go back any time.** One button switches between AI UI and standard Blender.

| Ask | Select | Switch |
|:---:|:---:|:---:|
| ![A chat request, with the room by day and by night](media/ask.webp) | ![One click selects the whole robot](media/select.webp) | ![Standard Blender and AI UI](media/switch.webp) |

## Install

You need Blender 5.1 or newer, and Claude Code or Codex installed and signed in.

1. Download `ai_ui_for_blender-0.4.5.zip` from the [latest release](https://github.com/anvibe/AI-UI-for-Blender/releases/latest). Do not unzip it.
2. In Blender, open **Edit > Preferences > Get Extensions**.
3. Open the arrow menu at the top right and choose **Install from Disk**. Pick the ZIP.
4. Under **Preferences > System**, turn on **Allow Online Access**. The chat needs it; the rest works without.
5. Click **AI UI** at the top right of the Blender window.

Shortcuts, chat controls, known limits and a map of the code are in the [guide](ai_studio/README.md).

## Before you use it

- **This is an early version.** So far it has only been tested on a Mac. Save your project before you try it.
- **The AI runs Python code in your open scene.** It asks before it removes things you made or replaces files, and you can choose to approve every change. These checks prevent accidents. They are not a sandbox against hostile code.
- **Your scene information goes to the AI you choose.** What you write, the images you add, and what the AI reads or sees in the scene, are sent to Anthropic or OpenAI under your own account and count toward your plan.
- **Your sign-in stays private.** The add-on never reads it, and it ignores API keys unless you allow them.

## Help improve it

Bug reports and ideas are welcome in [Issues](https://github.com/anvibe/AI-UI-for-Blender/issues). Please include your system, your Blender version, and the steps that show the problem. Reports from Windows and Linux are especially useful.

To build the ZIP from the source:

```bash
blender --command extension build --source-dir ai_studio
```

## License

The add-on is free software under the [GNU General Public License v3.0 or later](LICENSE).

AI UI is an independent project. It is not affiliated with or endorsed by the Blender Foundation, Anthropic or OpenAI. Blender, Claude and Codex are names of their respective owners.
