TOPS CIVIL ENGINEERING APP 3.0: THE ONLINE APP
2026 Easyplenty for the Department of Civil Engineering, TOPS
==========================================================================

WHERE THINGS ARE KEPT
  Nothing is kept in any cloud database or cloud storage. Only Google Drive and the devices:
  * The department (accounts, results, students, files): in the Google Drive of the person who looks
    after the app, folder "TOPS Civil Engineering / Server data (do not touch)". Saved there within
    about 20 seconds of every change. A full dated copy every day in "Daily backups" (14 kept).
  * Each lecturer and each student: their own Gmail, folder "TOPS Civil Engineering":
      Backups, Attendance, Tests, Results sent (PDF, Word and Excel).
  * Phones: the phone app keeps its own copy and works without a connection.
  The server (Render) only holds a working copy while it is awake.

HOSTING
  Render, free plan (web service "tops-civil-eng"). It sleeps after 15 minutes without visitors and
  wakes in about a minute on the next visit. To move to the paid plan later: Render, the service,
  Settings, Instance Type, choose Starter. Nothing else changes.

SETTINGS ON RENDER (Environment)
  GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET   the Google sign in key (Google Cloud, Credentials)
  TOPS_SETUP_CODE                          a private code for the first setup; also the first
                                           password of the Easyplenty account online
  TOPS_DRIVE_TOKEN                         given by the setup page after linking the Drive
  TOPS_DATA_DIR = /tmp/tops_data, PYTHON_VERSION = 3.11.9

MOVING THE DEPARTMENT FROM THE PC TO THE ONLINE APP
  1. On the PC: sign in as Easyplenty, open "My Google Drive", press "Download the whole department".
  2. Online: sign in as Easyplenty, open "My Google Drive", choose that file under
     "Bring the department from the PC" and press "Bring it online".
  3. Sign in again with the PC username and password.

STARTING THE ONLINE APP ON ANOTHER COMPUTER (for testing)
  python serve_cloud.py   (with the settings above)
