NXTV — Standalone Windows .exe (build project)
==============================================

This builds a single NXTV.exe that needs NO Python installed to run.
It bundles the app + the local proxy (which fixes CORS so live TV plays)
into one double-clickable file.

The .exe is compiled in the cloud by GitHub Actions on a Windows runner —
you don't need any tools on your PC.


WHAT'S IN HERE
--------------
  nxtv_server.py                 the local server + proxy (gets bundled)
  index.html                     the NXTV app (gets bundled inside the exe)
  nxtv.ico                       the custom NXTV app icon (T-remote mark)
  .github/workflows/build-exe.yml  the cloud build recipe


HOW TO BUILD (cloud, no installs)
---------------------------------
1. Create a NEW GitHub repo (e.g. "nxtv-exe") — keep it separate from your
   Android repo to avoid mixing the two workflows.
2. Upload these files, keeping the folder layout:
     - nxtv_server.py         (root)
     - index.html             (root)
     - .github/workflows/build-exe.yml
   (Create the workflow via "Add file > Create new file" and paste it, since
    dot-folders don't drag-drop well — same trick as the APK.)
3. Go to the Actions tab. "Build NXTV Windows EXE" runs automatically
   (~3-5 min).
4. Green check -> open the run -> Artifacts -> download "NXTV-windows-exe".
   Inside is NXTV.exe.


HOW TO RUN IT
-------------
- Double-click NXTV.exe.
- Your browser opens automatically at http://localhost:8777 with the app.
- Windows SmartScreen may warn "unknown publisher" the first time (the exe
  isn't code-signed). Click "More info" -> "Run anyway". This is expected
  for an unsigned personal app.

TO QUIT
-------
- On the Home screen there's a "Quit NXTV" button — click it to stop the
  app cleanly. (The exe runs windowless, so this is how you shut it down.)
- Or just end "NXTV.exe" in Task Manager.


UPDATING THE APP LATER
----------------------
Replace index.html with a newer version, commit, and the next build produces
a fresh NXTV.exe with your changes baked in.


NOTES
-----
- Size: roughly 10-15 MB. No Python or install needed on the target PC.
- The proxy inside sends a VLC user-agent and rewrites HLS playlists, so
  live TV works the same as the browser+server version.
- Not code-signed, so SmartScreen will warn once. Signing requires a paid
  certificate; "Run anyway" is fine for personal use.
