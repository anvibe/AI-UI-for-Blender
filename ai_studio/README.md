# AI UI for Blender

A minimal workspace: a large viewport, a small floating toolbar, and a chat that works on your scene through the Claude Code or Codex already installed on your computer. Your normal Blender stays one click away.

## Install
1. In Blender, open **Edit > Preferences > Get Extensions**.
2. Open the arrow menu at the top right and choose **Install from Disk**.
3. Pick `ai_ui_for_blender-0.4.5.zip`.
4. Under **Preferences > System**, turn on **Allow Online Access**. The chat needs it; the rest works without.
5. Click **AI UI** at the top right of the Blender window.

Click **Standard Blender** in the same corner to go back. Turning the add-on off also takes you back and removes its workspace.

## Requirements
- Blender 5.1 or newer
- [Claude Code](https://code.claude.com/docs) or [Codex](https://developers.openai.com/codex), installed and signed in. Run `claude` or `codex` once in a terminal to sign in.

If several versions are installed, the newest is used. You can set a path in the add-on preferences.

## Selecting
- **Click** selects a whole character: its skeleton and everything attached to it. **Double-click** selects only the part under the mouse.
- **Shift + click** adds a character, or lets go of one that is selected.
- **Objects**, next to **Chat**, shows Blender's own list of everything in the scene. Pick single parts there by hand. A click on a camera looks through it; orbit to leave it. The **0** key goes into the camera view and back out. The other number keys are off here, because in Blender they hide every collection but one.

## Animation
The last button of the toolbar shows or hides the play bar at the bottom of the viewport. It plays and pauses the animation (**Space** does the same). Drag the slider to move through it. The numbers are the current frame and the last frame. For keyframes, ask the chat or use Standard Blender.

## Chat
- The menu next to **Claude** shows the model that answers. Pick another one there; it applies from your next message.
- **Enter** sends. **Shift + Enter** starts a new line.
- You can send while the AI is still working: the message waits in the chat and goes out when the answer is done. The **x** takes it back out. **Stop** puts waiting messages back into the message box.
- The **picture** button adds reference images to your message.
- The **pointer** button brings something from the scene into your message: click it in the viewport. A click takes a whole character, a double-click only one part, and Shift lets you point at several things. The AI also gets the exact spot you clicked. **Esc** cancels.
- The **eye** button asks the AI to look at the viewport before it answers.
- To copy a message, move the mouse over it and click the copy button, or press **Cmd+C**. The clock menu copies the whole conversation.
- Pictures and things you pointed at wait above your message. Click one to take it out.
- Click a step to see its code and result.
- The clock button opens earlier conversations and copies the current one.
- Each change is one undo step. **Stop** also rolls back a change that is still running.

## What the AI can do
Read the scene and selection, inspect objects, run Blender Python, look at the viewport or through the camera, import and export files, and undo. It can only use these tools: the file and terminal tools of Claude Code are switched off, and Codex runs in its read-only sandbox.

## Safety
- It cannot save, open or close your project, change preferences, or start other programs.
- It asks before it removes things you made, or writes or replaces files.
- Renders you ask for start right away and never replace a file. They run beside Blender, so you can keep working, and **Stop** ends them. You can choose to approve every change in the preferences.
- A change that fails or runs too long is rolled back.
- Only programs that hold a random key can reach Blender. The key lives in a private file and is new each time; the connection never leaves this computer.
- Sign-ins stay inside Claude Code and Codex. The add-on never reads them.
- API keys set on your computer are ignored unless you allow them, so nothing is billed to them by accident.

These checks prevent accidents. They are not a sandbox against hostile code, so read a step before you allow it.

What you write, the images you add, and what the AI reads from the scene, are sent to Anthropic or OpenAI under your own account. This add-on is meant for personal use with your own sign-in. Anthropic does not allow products that offer Claude sign-in to other people; such a product needs an API key.

## Limits of Blender's interface
- Workspace tabs cannot be hidden by themselves, so the whole top bar is replaced while AI UI is open.
- Blender keeps small arrows on the edges of an area to bring back hidden panels.
- The chat is not a native text field, so its text cannot be selected with the mouse. Use Copy Conversation.
- Blender runs Python on its main thread. The viewport stays responsive while the AI thinks, but pauses while a change is applied.
- A saved project keeps the AI UI workspace. Without the add-on it opens as a viewport with two empty text editors.

## Files
| File | Purpose |
|---|---|
| `workspace.py` | Creates, opens and leaves the workspace; top bar |
| `viewport.py`, `toolbar.py`, `draw.py`, `icons/` | Viewport, floating toolbar, drawing |
| `playbar.py` | Play, pause, slider and frame count |
| `chat_panel.py`, `session.py` | Chat, conversation history |
| `cameras.py` | Looking through a camera from the list |
| `models.py` | The model menu |
| `language.py` | Finds the language you write in, so the AI answers in it |
| `attach.py` | Reference images and the pointer |
| `operators.py` | Send, stop, shortcuts, main-thread timer |
| `selection.py` | Whole characters or single parts |
| `execution.py`, `scene_context.py` | Checks, runs and rolls back changes; reads the scene |
| `bridge/` | Local MCP server, Claude Code and Codex connections |
| `state.py`, `preferences.py` | Shared state, settings |

## Build
```bash
blender --command extension build --source-dir ai_studio
```
