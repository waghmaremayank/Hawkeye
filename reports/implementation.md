# Initial milestone

The user's scope is object detection, clip-local tracking, a polished functional UI, PyTorch VideoResNet, and Frigate. “30%” describes this bounded first milestone and is not a measured percentage of project completion.

The user chose local application platform review and then explicitly requested implementation inside `hawkeye-fusion/The_Project_Main`. This implementation follows that later instruction. A complete eight-pass gstack DX plan review was not performed or claimed.

## Delivered workflow

1. Start the local app using a PowerShell launcher.
2. Upload an authorized clip or select the copied local example.
3. Validate and prepare silent H.264 playback.
4. Run actual pretrained object detection, clip-local association, and separate VideoResNet inference.
5. Persist progress and results in the local library.
6. Play, pause, scrub, filter object classes and scores, and select tracks.
7. Import Frigate event recordings when an authorized instance is configured.

## Implementation decisions

SSDLite was added because VideoResNet is an action classifier and cannot supply the requested object boxes. It shares the existing torchvision dependency. Frigate supplies recordings through an adapter, while uploaded and imported files share one local analysis path.

The UI uses native HTML, CSS, and JavaScript to avoid a frontend build service. Playback controls, the timeline, status messages, and filters all support clip review. Reduced-motion preferences remove progress animation while retaining state changes.

The nested `Hawkeye/` repository and its existing `req.md` were preserved. The app resides directly in `The_Project_Main`, so it is outside that nested repository's Git tracking. No commit, push, or repository migration was performed.

## Deferred scope

Training and evaluation of a violence classifier, OSINT, STIX, correlation, language-model summaries, advanced audit chains, live camera surveillance, and public deployment remain deferred. The original guide remains intact as future context.
