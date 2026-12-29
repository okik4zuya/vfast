vfast Editor
============

1. Extract the WHOLE zip first (right-click the zip > Extract All...).
   Started from inside the zip the program cannot work: Windows then takes out only the exe
   ("Failed to load Python DLL").
2. Open the extracted folder and start vfast-editor.exe.
   Windows may say "Windows protected your PC", because the program is not signed:
   More info > Run anyway.

Keep all files together. To move the program, move the whole folder.

Optional, each is one double click:
  register.bat     a shortcut on the Desktop, and right-click a video or audio file >
                   "Edit with vfast Editor"
                   (Windows 11: under "Show more options")
  unregister.bat   takes both away again
After moving the folder, run register.bat again.

Your work is saved beside each video (<name>.edit.json and the folder <name>.edit); the video
itself is never changed. Beside an audio file the names keep its ending (<name>.mp3.edit.json).

Audio files as the result: MP3 and M4A are encoded again with 192 kbit/s, WAV and FLAC have 16
bit. Each clip gets a fade of 5 ms at both ends, so that no cut clicks. An MP3 comes out 0.26 dB
quieter: the encoder does that to avoid distortion.

To remove the program: run unregister.bat if you used register.bat, then delete this folder.

The folder bin holds separate programs under their own licences: ffmpeg and ffprobe (GPL v3,
https://ffmpeg.org, build from https://www.gyan.dev/ffmpeg/builds/) and mpv (GPL v2 or later,
https://mpv.io).
