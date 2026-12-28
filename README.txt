TOPS RESULT WEB  v1.0
Result management shared over LAN and WiFi — Engr. Isiaka Adigun H. (Easyplenty)
=====================================================================

HOW IT WORKS
  One PC (the "host") runs the app. Every phone, tablet or laptop connected
  to the same WiFi router, LAN switch or the host's Mobile Hotspot opens the
  app in a browser (Chrome, Opera, Safari...). Nothing is installed on the
  phones. No internet is needed after setup — fonts, styles and scripts are
  all inside this folder.

FIRST-TIME SETUP (on the host PC, Windows)
  1. Install Python 3.10 or newer from python.org
     (tick "Add Python to PATH" on the first screen).
  2. Double-click install.bat          (needs internet this one time)
  3. Right-click allow_firewall.bat -> Run as administrator   (once only)
  4. Double-click start.bat
     If Windows asks "Allow access?", tick BOTH Private and Public, then Allow.

  The black window shows the address to use, e.g.
        On phones / other PCs:   http://192.168.0.105:5000
  Keep that window open while people are working. Closing it stops the app.

CONNECTING PHONES / OTHER PCs
  - Join the same WiFi or LAN as the host PC.
  - No router? On the host: Settings -> Network -> Mobile hotspot -> On,
    and let phones join that hotspot.
  - Type the address from the black window into the phone's browser
    (http:// not https://). The address also shows on the Dashboard and on
    Settings & network.
  - Tip: the router may give the host a new address after a restart. In the
    router settings, "reserve" the host's address so it never changes.

FIRST SIGN-IN
  Username: admin     Password: admin123
  You must change this password straight away.
  Then: Settings & network -> set institution/department and upload the logo.
        Staff accounts -> add the HOD, Examiner(s) and Lecturers
        (or allow lecturers to create their own accounts).

ROLES
  Lecturer   creates result sheets, types or imports scores, submits them.
             Sees only their own sheets.
  Examiner / HOD
             reviews every submitted sheet: Approve (signed) or Return with a
             note. Cannot change a lecturer's scores. Sees broadsheets.
             HOD can also add staff, reset passwords and download backups.
  Admin      everything, plus changing roles and deleting accounts.
             The last administrator can never be removed.

RESULT FLOW
  Draft -> Submitted -> Approved      (or Returned -> corrected -> re-submitted)
  - Signatures: every user uploads a signature once under My Account; it is
    required to submit or approve and is printed on the score sheet.
  - Only APPROVED sheets appear in the Broadsheet & GPA page and in the
    student result checker.

NEW RESULT SHEET — THREE STEPS (same as the desktop app)
  Course Information: session, course code/title, semester, level, units.

  1. Import Data
     - Browse Excel / CSV File or Browse Word (.docx) File with
       Matric No. | Student Name | PBT score | Attendance (optional).
       Title rows above the header are skipped.
     - Column Mapping: pick which column is Matric No., Student Name,
       PBT score [required] and Attendance. Best guesses are pre-selected.
     - Tick "Include a separate TEST score column" if TEST comes from the file.
     - Replace all students, or Merge (update matching matric numbers).
     - Import from a Score Sheet (PDF / Word / Excel): for students who already
       have CA, TEST, CBT, PBT, Total — their scores are kept as given.
     - Clear Data, Excel Template, Word Template, and a Student Preview.

  2. Formula & Percentages
       CA   = (PBT / PBT%) x CA%          [round-up]
       TEST = (PBT / PBT%) x TEST%        [round-up]  (or separate TEST column)
       CBT  = (PBT / PBT%) x CBT%         [round-up]
       PRACTICAL = (PBT / PBT%) x PRACT%  [round-up, optional]
       PBT  = raw value                   [round-up]
       TOTAL = CA + TEST + CBT [+ PRACTICAL] + PBT   [round-up, maximum 85 by default]
     - PBT percentage (denominator), every percentage and the Total maximum
       can be changed; the Preview column shows the effect live.
     - Attendance: one mark for ALL students, or a column per student.
       Gate OFF shows ATT%, Total and Grade; Gate ON shows "No ATT" for
       anyone below the threshold. ATT is never added to the Total.
     - Press "Compute & show Results".

  3. Results Table
     - Edit PBT raw / TEST / ATT% in the yellow boxes; CA, TEST, CBT, PRACT,
       PBT, Total and Grade recalculate instantly. Press Save & recompute.
     - On a PC you can paste columns copied from Excel.
     - Print / PDF, Download Excel, then Submit for review.

GRADING (TOPS / NBTE)
  A 75-100 (4.00)  AB 70-74 (3.50)  B 65-69 (3.25)  BC 60-64 (3.00)
  C 55-59 (2.75)   CD 50-54 (2.50)  D 45-49 (2.25)  E 40-44 (2.00)  F 0-39 (0.00)

STUDENTS
  Students open the same address and tap "Students: check result" (or go to
  /check), enter their matric number and see approved results with semester
  GPA and CGPA. Turn this off any time in Settings.

PRINTING / PDF
  Every score sheet and broadsheet has "Print / PDF" (choose Save as PDF on a
  phone; choose Landscape for broadsheets) and "Download Excel".

BACKUP — PLEASE DO THIS
  All data lives in one permanent folder:  C:\TOPS_Result_Data   (see v2.5 below).
  Backup & Restore -> Download backup now  (safe while people are working),
  and keep copies on a flash drive / Google Drive.

CHANGING THE PORT
  Default port is 5000. To use another, e.g. 8080:
     set TOPS_PORT=8080   then   python app.py
  (and change 5000 to 8080 inside allow_firewall.bat)

TROUBLESHOOTING
  Phone says "site can't be reached":
    - Is the black window still open on the host?
    - Is the phone on the SAME WiFi/hotspot? (mobile data must not be used)
    - Did you run allow_firewall.bat as administrator?
    - Typed http:// (not https://) and :5000 at the end?
    - Some routers have "AP/client isolation" on guest WiFi — use the main
      WiFi or turn isolation off.
  "Your form expired": refresh the page and try again.

LOAD SAVED WORK (v2.0)
  Each course is saved ONCE (lecturer + course + level + semester + session + mode).
  Every change replaces the saved copy; making the same course again opens the
  existing one instead of a copy.
  Tick results, then:
    Restore Selected  - open in the Results Table
    Delete Selected   - delete (drafts / returned only; admin can delete any)
    Selected / ALL    - Word, PDF, Excel. Several: separate files (ZIP) or one file
    Heading           - untick for the table only (no heading / sign lines)
    Matric & Total    - one file per course named by course code (CEC 301.xlsx),
                        columns Matric No | Total. Selected, a folder, or ALL (ZIP)
    Folders           - New, Rename, Move, Copy, Export folder, Remove folder

BACKUP & RESTORE (sidebar, every account)
  Admin     backs up / restores EVERYBODY (accounts, results, settings, logo)
  HOD       all lecturers and examiners + own work
  Examiner  all lecturers and examiners + own work
  Lecturer  own work
  Restoring replaces results that already exist - it never makes duplicates.

STAGE 2 (v2.1) — inside Load Saved Work
  Total only            tick before exporting: S/N | Matric No. | Student Name | Total
  Adjust Saved Marks    type/paste or upload matric numbers; every saved course of those
                        students is listed with CA / TEST / CBT boxes. Type the final mark
                        (or use Quick add to the ticked rows) and Apply. Limits apply,
                        Total/Grade recompute, the saved result is replaced (no copy).
  Edit Matric / Name    search a matric or name, correct it, Save. Optionally fixes the
                        same student's name in all your other saved results.
  Export by grade/matric  e.g. all F students in the ticked courses, or chosen matric
                        numbers across all results, in PDF / Word / Excel.
  Only Draft / Returned results can be changed; submitted or approved ones are locked.

STAGE 3 (v2.2)
  Student Register (sidebar + Load Saved Work, every account)
    One row per student: matric + name. Tabs ND I / ND II / HND I / HND II / Others
    for the session you pick — the level is worked out from the matric year
    (24HCE in 2025/2026 = HND II). Full/Part Time from the matric (PCE / HPCE = PT).
    Import names from Word / Excel / CSV / PDF (all tables / pages are read),
    or "Add students from saved results". Edit names, matrics and mode in place,
    add one student, export PDF / Word / Excel. Only HOD / Examiner / Admin can delete.
    Re-importing never duplicates: the same matric is updated.
  Success Failure Rate (Accreditation) — HOD / Examiner / Admin
    Choose session, level, mode, all saved or approved only -> per semester table
    S/n | Course code | Course Name | Registered Student | No. of Passes |
    No. of Failures | % Success, then OVERALL SUCCESS RATE. PDF / Word / Excel.
    % Success = passes / registered x 100 (whole number);
    overall = average of the courses' % Success (1 decimal, shown as 2 decimals).
  The register is included in HOD / Examiner / Admin backups.

UPLOAD BROADSHEET(S) — Success Failure Rate (v2.3)
  Success Failure Rate -> tab "From broadsheet(s) PDF" -> choose one or many
  Semester Detail Result Sheet PDFs at once (Ctrl / Shift) -> Upload & analyse.
  From each broadsheet: heading (level, semester, session, department), the
  course legend on page 1 (code -> course title) and every student's score.
  Registered = students with a score in the course; Passes = score >= pass mark
  (40, changeable, press Recount); each broadsheet = its own semester section,
  ordered ND I 1st, ND I 2nd, ND II 1st ... Unreadable files are skipped and named.
  The upload stays until you upload again or press Clear. Export PDF / Word / Excel.

ALL GRADE (v2.4) — Success Failure Rate page, Admin / HOD / Examiner
  Works on the saved results you analysed or on the uploaded broadsheet(s).
  Grade: all grades (A, AB, B, BC, C, CD, D, E, F) or one grade; F = all students
  who failed. Course: one course or all courses.
  Output: one single file, separate files one per course (ZIP), or separate
  files one per grade (ZIP, e.g. "Grade F.pdf"). PDF / Word / Excel.
  Each course starts with a GRADE SUMMARY (how many got A ... F); grades with
  nobody are left out.

EVERYBODY'S WORK IS KEPT (v2.5)
  Permanent data folder   C:\TOPS_Result_Data holds every account, saved result, Tab 2
                          percentages and max limits, Tab 3 marks, signatures, folders,
                          Student Register, settings and logo. Every new version uses the same
                          folder, so updating never loses anything. The first time v2.5 starts it
                          copies in the data of your previous version (the old folder is left as
                          it was). Another drive? Put one line, e.g. D:\TOPS_Result_Data, in a
                          file named data_folder.txt next to app.py.
  Saved as you type       Tab 2 and Tab 3 save automatically ("Saved automatically 11:42").
                          Signing out saves any last change first.
  Tab 2 remembered        Your last percentages, PBT %, Total maximum, attendance settings and
                          max limits are the starting values of your next new result sheet.
                          Each saved sheet keeps its own values.
  Automatic backups       At every sign-out, every 15 minutes and when the app starts (only when
                          something changed). The newest 20 are kept in
                          C:\TOPS_Result_Data\auto_backups. Admin: Backup & Restore ->
                          Automatic backups -> Download / Restore (the state just before a
                          restore is saved too, so a restore can be undone).

RESTORE DESKTOP APP BACKUP (v2.5) - Backup & Restore page, every account
  Choose the desktop backup .json (desktop: Admin -> Backup to File, a file from
  ...\CivilEngResultManager\auto_backups, or app_data.json).
  Admin / HOD / Examiner choose where the results go: my account, a staff account, or a new
  lecturer account (name, username, password). A lecturer restores into their own account.
  Comes across: every Work Saver result with its percentages, max limits and bonuses (each
  student's CA/TEST/CBT/PBT/Total/Grade is checked against the desktop), folders, Student
  Register names, Tab 2 starting values and the signature. No duplicates: a course already
  saved is replaced; if the desktop saved one course twice, the newest copy is kept.
  Restored results are drafts - check them and submit them on the web.

SIGNATURES (v2.5.1)
  Upload your signature once under My Account; it stays until you replace it.
  Lecturer's Sign/Date  the lecturer's own signature is printed automatically on every score
                        sheet they own (PDF, Word, Excel, Print), drafts included. The date is the
                        day the result was submitted to the HOD (blank until then).
  HOD's Sign/Date       filled automatically when the HOD approves: HOD's signature + approval date.
                        If an Examiner or the Admin approves, the HOD line stays blank - only the
                        HOD's own signature goes on it.
  Export by grade/matric (Load Saved Work) is printed without signatures.

LOAD SAVED WORK TABLE (v2.6)
  At the top of Load Saved Work: one table of every saved result
    Save Name | Code | Level | Session | Students | Status | Saved At
  grouped in purple FOLDER rows; results not in a folder are grouped by their SESSION (taken
  from the sheet heading). HOD / Examiner / Admin choosing "All lecturers" also see each
  lecturer's name row inside the group.
  Click = select one   Ctrl-click = add/remove   Shift-click = a range   (phone: each tap adds)
  Double-click (or Enter) = open in Tab 3     Delete key = delete the selected (asks first)
  Search saves, Zoom A- / A+, tick a group row to select the whole folder/session, click a
  group name to fold it. All the buttons below work on the rows selected in the table.

v2.6.1
  Matric & Total   an absent student (no score) has an EMPTY Total cell (v2.8.1). No ATT stays as it is.
  Export by grade / matric   the sheet now has a Grade column after Total (absent = ABS),
                   also with "Total only": S/N | Matric No. | Student Name | Total | Grade.
                   Normal score sheets are unchanged (no Grade column).

LOAD SAVED WORK — NEW LOOK (v2.7)
  Select results in the table and a green action bar slides up at the bottom:
    Open · Word · PDF · Excel · Matric & Total · Move to folder · Delete · X (clear)
  Under the table, five cards:
    Export          Selected / Everything in the list as Word · PDF · Excel;
                    switches: separate files (ZIP) or one combined file, Heading & sign lines, Total only
    Matric & Total  Selected · a folder · ALL  (Matric No | Total, absent = empty cell)
    Export by grade / matric   tap a grade chip (All, A ... F, ABS, No ATT), optional matric
                    numbers, selected courses or all in list, then PDF · Word · Excel
    Folders         choose a folder, + New, Move here, Copy here, Rename, Remove, Export folder
    Tools           Adjust Saved Marks · Edit Matric / Name · Student Register ·
                    Success Failure Rate (HOD / Examiner / Admin)
  Buttons that need a selection make the table glow if nothing is selected yet.

STUDENT REGISTER — RERUNNERS (v2.8)
  The "Others" tab is now "Rerunners": students past their final year in the session chosen.
  They are grouped by their year (set), ND and HND separate, newest first, each split Full /
  Part Time — e.g. RERUNNERS — 2023 SET — ND · Full Time. Exports (PDF / Word / Excel) use
  the same groups.
  A badly written matric number (not like 23NCE016) stays with its fellow: it takes the year,
  ND/HND and mode of the matric just above it in the register (the order names were imported
  or added) and is marked "check matric" on screen (not in exports) so it can be corrected.

v2.9 — STAGE 1: COMMENTS, DELETE, PULL BACK, VIEW ONLY
  Comments    On every result the HOD can write to the lecturer and the lecturer replies
              (💬 Comments in the sidebar shows new messages). Returning / approving also
              appears in the conversation. Examiner and Admin can read conversations only;
              on their OWN results they talk with the HOD like any lecturer.
  Delete      Everybody can delete only their OWN results, and only while it is a DRAFT.
              Nobody (not even Admin) can delete another person's result.
  Pull back   A submitted result that is still awaiting review can be pulled back by its
              lecturer, edited and re-submitted. Approved results stay locked.
  View only   HOD / Examiner / Admin see a "VIEW ONLY" results preview of other people's
              results: no Formula & Percentages tab, no settings — every person's settings
              are private and stay saved until they change them.

v3.0 — STAGE 2: COURSE ALLOCATION (sidebar: Course Allocation)
  Semester by semester (choose the session and First / Second at the top).
  HOD / Admin / Examiner:
    Import document   your Word allocation (.docx) — lecturers, courses, class, CH, CU and (P)
                      are read; it replaces that semester's list.
    Copy from another semester, or type / change rows in "Edit — By lecturer": course code
                      (title, class, CH, CU fill in from the curriculum), Practical only, move a
                      course to another lecturer, remove, add.
    Heading details   Ref number, notice to lecturers, HOD's name for the sign-off.
    Curriculum        upload the course structure (Word / Excel / CSV / PDF) or type courses.
    Lecturers         upload or type names (with Engr., Mr., Mrs.), link each to their account.
    Publish           lecturers can see and print it only after Publish (Unpublish takes it back).
  Everybody: By lecturer · By class · My courses (with "Start result sheet", which fills the
  new result sheet), PDF / Word / Excel in the new design (Part A by lecturer, Part B by class).
  A draft printed by an editor carries a faint DRAFT mark.

v3.1 — STAGE 3: TIME TABLE (sidebar: Time Table)
  Periods 8–10, 10–12, 12–2, Monday to Friday; one grid per class (ND 1 / ND 2 / HND 1 /
  HND 2 Civil — change the list under Settings); Full Time and Part Time together.
  HOD / Admin / Examiner:
    ① General courses   enter the GNS / school-wide periods the school gives first (code, title,
                        venue, day, period, classes). They are locked.
    ⚡ Generate          fills only the FREE periods with the department's courses from the
                        Course Allocation: CH ÷ 2 periods a week, no lecturer in two classes at
                        once, not the same course twice a day where possible. It tells you what
                        could not be placed and why.
    ↻ Re-arrange        re-does all department periods that are not locked (🔒).
    Class tabs          change any slot: course, general course, venue, 🔒 lock; the numbers show
                        periods placed / needed. Clashes (same lecturer or venue in two classes at
                        once — a combined lecture of the SAME course is allowed) are shown in red.
    Venues              editable list with capacity.
    Publish             lecturers see and print it only after Publish.
  Everybody: Master, each class, ⭐ My time table; PDF (master page + one page per class with a
  course key) / Word / Excel.

v3.2 — STAGE 4: PROJECT SUPERVISION (sidebar: Project Supervision)
  Session by session. Each entry is a group of 1 or more students (1 = individual project), with one
  or two supervisors from the Lecturers list; ND and HND can each be group or individual.
  HOD / Admin / Examiner:
    Import document   your Word supervision list; ranges like 24NCE001 TO 24NCE006 are opened out.
                      You then confirm who each supervisor is (different spellings of one person are
                      joined automatically; a new name can be added to the Lecturers list).
    Edit groups       change supervisors, mode, remark; edit the matric numbers to move students;
                      add groups (or "one project each" for individual projects). Students in two
                      groups are flagged.
    Project Coordinator  appointed by the HOD (or Admin) — receives the topics in stage 5.
    Publish           lecturers see and print it only after Publish.
  Everybody: Summary (students per supervisor), HND II, ND II, ⭐ My project students — always with
  the students' FULL NAMES from the Student Register. PDF / Word / Excel in the new design.

v3.3 — STAGE 5: PROJECT TOPICS
  Supervisors: Project Supervision -> ⭐ My project students -> type the topic of each project
  (individual or group) -> Send to Coordinator. No approval step:
    - a topic already sent this session, or used in the last three sessions (topic bank), is
      refused at once with a warning — choose another one. Very similar wording is caught too.
    - first come, first served; one topic per project (it can be changed or removed).
  Project Coordinator (appointed by the HOD), Admin and HOD: sidebar "Project Topics" —
    Received (in the order they came), Awaiting a topic, Topic bank (search; add old topics from
    past years so the three-year rule checks them). They can correct or remove a topic and
    "accept anyway". Topics list PDF / Word / Excel; topic bank Excel.
  Admin rule: the Admin can do everything the HOD and the Coordinator can (including writing
  comments to lecturers). Only the HOD's own signature goes on the HOD's Sign/Date line.

v3.4 — CURRICULUM (Course Allocation -> 📚 Curriculum)
  Upload the NBTE curriculum PDF (ND or HND). The app finds by itself where the Curriculum Table
  starts (it skips the contents page) and where the Course Specifications start — whatever the
  page numbers. Every course is read with L, T, P, CU, CH and pre-requisite, by class and
  semester; P > 0 or a Practical Content section = practical.
  Edit anything — especially the course code and title (e.g. NBTE CEC 202 taught as CEC 221);
  uploading again keeps your codes and titles. "Content" links a course to its NBTE specification
  when the curriculum printed it under another code (e.g. CAD as CEC 317).
  Lecturers: ⭐ My courses -> ⬇ Course content = the ORIGINAL NBTE Course Specification pages of
  their own course, with a cover page (code, title, class, L-T-P, CU, CH, PRACTICAL yes / theory
  only). A "Practical only" lecturer gets only the Practical Content. GNS content comes from the
  General Studies Department.
  Re-export the whole curriculum (or ND / HND only) as PDF / Word / Excel any time; the original
  PDF files can be downloaded again too.
  (install.bat installs the new package "pypdf" — run install.bat once after updating.)

v3.5 — EVERYTHING EDITABLE + CHAT INDICATORS + NEW LOGOUT BUTTON
  Time Table -> 🕘 Days & periods: tick the lecture days (Mon–Sun) and type
    each period's start and end (e.g. 2:00 – 4:00). Add a period in an empty
    row; empty a row to remove it. Placed slots move with their day/period;
    a removed day or period takes its slots off. Each semester keeps its own.
  Project Topics -> 🏦 Topic bank: old uploaded topics can be corrected
    (topic, session, programme) or deleted. Topics sent in the app are edited
    in "Received".
  Project Supervision -> Edit: each group has a Programme box (ND / HND).
  Curriculum: new "Practical" tick box per course. It is ticked automatically
    (P > 0 or Practical Content), but you can tick/untick it; a hand-set
    tick (✎) is kept when the curriculum is uploaded again.
  Comments: edit ✎ or delete 🗑 your own messages (others see "✎ edited" or
    "This message was deleted"). Indicators: ✓ Sent / ✓✓ Seen on your
    messages, "● New" and a "new message(s)" line on unread ones, a pulsing
    count in the side menu and a 💬 badge in the top bar.
  Top bar: red LOGOUT power button (still saves your work before leaving).

v3.6 — FULL CURRICULUM, PROJECT ALLOCATION FROM RECORDS, APPROVAL NOTICE
  Curriculum: choose the ND and the HND PDF together in one upload. Every
    course is placed in its level and semester — ND I / ND II / HND I / HND II,
    1st and 2nd semester (8 tabs). Other departments' service courses sit
    under "Other classes".
  The curriculum is used everywhere: on New result sheet, type or pick the
    course code and the title, units, level and semester fill in by themselves.
  Correcting a code, title or units in the curriculum changes it AT ONCE in
    the Course Allocation, the Time Table and every result that is not yet
    approved. Approved results are locked and stay as they are.
  Approved results: the lecturer gets a notice on the Dashboard (and a green
    ✓ count beside Load Saved Work). An approved result can no longer be
    changed; it stays in Load Saved Work and can be printed / exported any time.
  Project Supervision -> 🎲 Allocate from records (Coordinator, HOD, Admin,
    Examiner):
    1. Students from: the results of HND I / ND I (Second, First or both
       semesters of a session), the Student Register, or a typed list.
       Failed students are included; ABS in BOTH semesters are left out;
       rerunners are included only if they have not passed a project;
       students already allocated are skipped.
    2. Share them 1-1, 2-2 or 3-3, ordered by results (best first, snake
       order — recommended), by matric or at random.
    3. Tick the lecturers -> Preview shows every total first -> Start.
    Each lecturer sees the students in ⭐ My project students: Accept, Make one
    group / Split group (the lecturer decides), or Reject with a reason.
    Rejected projects appear under ↩ Rejected for the Coordinator to give to
    another lecturer; every rejection is kept in the Rejection record.

v3.6.1 — CONTENT LINKS SUGGESTED AUTOMATICALLY
  On the Curriculum page, a course with no course content is matched by its
  TITLE to the specification pages printed in the NBTE book under another
  code (e.g. CEC 211 Civil Engineering Construction III -> CEC 213,
  CEC 313 Engineer in Society -> MEC 311, CEC 312 / CEC 315 CAD -> CEC 317).
  The suggestion is pre-selected and marked ✨ — check it and press Save.
  Courses with no specification in the book (MEC 101, MEC 102, MTH 311,
  CEC 403, CEC 402 Project) stay "none".

v3.6.2 — EVERYTHING KEPT TOGETHER WITH THE CURRICULUM
  Course Allocation: changing a course's code or title there now changes the
    curriculum too, and from there the Time Table and every result not yet
    approved. A code that already exists for that class and semester is
    refused (two courses cannot share a code) and the row is put back.
  Result sheet: if the code is not in the curriculum for that level and
    semester (or the title differs) the lecturer sees a warning such as
    "CEC 307 is not in the curriculum ... Did you mean CEC 308?" with a
    one-click button to use the curriculum's code, title and units.
  Curriculum -> 🔍 Check allocation, time table & results: lists everything
    that does not match the curriculum with the suggested fix; tick and Fix.
    Approved results are never changed.

v3.7 — SEMESTER DETAIL RESULT SHEET (the official broadsheet)
  Side menu -> 📜 Detail Result Sheet. Choose session, semester, class, mode
  (Full Time and Part Time are always separate) and The class (its own set)
  or Rerunners (older sets).
  It is produced ONLY when every course of that class and semester is
  approved; otherwise it lists the remaining courses and where each one is
  (not started / with which lecturer / awaiting review). A course not taught
  that semester can be marked "Not offered this semester" (undo any time).
  Download PDF, Word or Excel in the official layout: page 1 with the course
  table (Status C/E/G, Units), SUMMARY, SCORE GRADING and GRADUATION REQ.;
  then every student: score over grade per course, OTHER COURSES, PREVIOUS /
  PRESENT / CUMMULATIVE TNU-TCP-GPA and REMARKS; last page H.O.D's, Dean's
  and Rector's signatures; "AB PAPER NO:" and "Page x of y Printed:" on every
  page. Tested against the official 2023/2024 ND 1 FT sheet: all 89 students,
  remarks, failed-course lists and summary match.
  Rules (⚙ Rules on the page, HOD / Admin / Examiner — all editable):
    PASS / FAIL (with carry-overs) / WARNING when the cumulative GPA is
    below 2.00 / WITHDRAWN when a carry-over is not cleared after 2 years.
    A student ABS in a course (registered) owes it; a student not on the
    course's sheet did not register for it. A carry-over re-sat with another
    class appears under OTHER COURSES and counts in TNU / TCP; once passed it
    leaves the REMARKS.
    Graduation requirements are added up from the curriculum (Core / GNS /
    Electives) or typed in.
  Curriculum: new Status column (C core, E elective, G general studies).

v3.8 — EVERYTHING THAT REMAINED FROM THE DESKTOP RESULT MANAGER
  Detail Result Sheet page (📜):
    • AB PAPER NO: type it once per sheet (e.g. 267CB) — prints on every page.
    • ⚙ Rules: H.O.D's, Dean's and Rector's NAMES (print under the signature
      lines on every report) and the registration limits (20–30 units).
    • 📋 Summary Result Sheet — PASS LIST and FAIL LIST with PREVIOUS / PRESENT /
      CUMMULATIVE, the summary box and signatures (PDF, Word, Excel).
    • 📈 Course Statistics — registered, sat, absent, highest, lowest,
      average, passed, failed, pass rate per course.
    • A warning lists students registered outside the unit limits.
  Reports (📚, side menu):
    • 🎓 Grand Result — a set (ND/HND, FT/PT, year of entry) across all four
      semesters: each semester's TNU/TCP/GPA, cumulative, carry-overs,
      classification and the graduation check (Core / GNS / Electives).
    • 🏅 Honours List — UPPER CREDIT / LOWER CREDIT / PASS / RERUNNER
      (no Distinction), plus withdrawn.
    • 🏛 Senate Report — totals, pass rate, withdrawals, classification
      spread, semester by semester, the courses with the most failures.
    • 📄 Transcript — any student by matric number: every semester, GPA and
      CGPA, final class, outstanding carry-overs; logo on both sides, gold
      line, H.O.D / Dean / Rector signatures with dates.
    • 🧾 Carry-over Register & Finalise — each carry-over, when it was failed,
      RESIT DUE IN (same semester number rule), attempts and time used;
      students past the time limit are marked LIMIT EXCEEDED and can be
      CONFIRMED WITHDRAWN (records are kept, undo possible). FINALISE the
      semester once every course is approved.
    All reports: PDF, Word and Excel.
  Student result check: the class names no longer include "Distinction".

v3.9 — PROJECT COURSES, SUPPLEMENTARY STUDENTS, COLLATE, VENUE UPLOAD
  Graduation requirements (Core / GNS / Electives) can be edited on the
    Detail Result Sheet page (⚙ Rules) and on Reports -> Grand Result /
    Honours (🎓 Graduation requirements — edit). Empty = add up the curriculum.
  Venues (Time Table -> 🏫 Venues): upload the list (Excel, CSV, Word or PDF —
    venue name and capacity columns) or type them; a venue is never added twice.
  Project course type (a result sheet's Step 2): "🎓 This is a project course".
    • One total score, or 2 or 3 assessors (you name them, e.g. Supervisor /
      Panel / Examiner) combined by simple average or by weights (e.g. 40/60).
    • Enter the scores in the Results Table or upload them (Step 1 maps the
      assessor / total columns). Grade from the same NBTE scale; round-up
      rule applies; a blank assessor counts as 0.
    • Exports (PDF / Word / Excel / print) keep the official score-sheet format
      with the assessors' columns under "Assessors".
    • "Use Standard" switches back at any time (the students are kept).
  Supplementary students (Results Table, while a Draft / Returned): ➕ Add
    students — upload a list or type "MATRIC NAME" lines. New students are
    added (ABS until scored), a changed name is updated, nobody twice.
  Collate lecturer results (Load Saved Work -> 📥 Collate lecturer results):
    choose many lecturers' score sheets at once (Word / Excel / PDF), give a
    folder name; each file becomes a saved result (course, session, semester,
    level, mode from its heading — or from the boxes), scores kept exactly,
    filed into the folder. A course already saved is replaced, not doubled;
    submitted / approved results are never touched.

v3.9.1 — "Powered by Engr. Isiaka Adigun.H · Easyplenty" on the sign-in page and at
  the foot of the side menu — on screen only, never on exports or printouts.

v3.9.2 — APPROVE ALL IN A FOLDER, PICK A WHOLE FOLDER, FASTER
  Load Saved Work -> ✅ Approve all in a folder (HOD / Admin / Examiner):
    choose ANY folder from the list — every result in it is approved and signed
    at once (your own collated drafts and lecturers' submitted results; a
    lecturer's unsubmitted draft is left for them). Then the Detail Result
    Sheet / Reports can be produced.
  Collate lecturer results: pick the files, OR pick a whole folder from this
    computer (only Word / Excel / CSV / PDF files in it are used). Matric &
    Total files work: name each file by its course code (e.g. CEC 101.xlsx)
    and set Session / Semester / Level / Mode in the boxes.
  Speed: faster database settings on Windows, the browser now keeps the style
    and fonts instead of downloading them on every page, broadsheet / report
    pages read the results once (Grand Result about twice as fast).
  IF THE APP STILL FEELS SLOW — see "SPEED TIPS" below.

SPEED TIPS
  1. Run install.bat once (it installs "waitress", the fast server). The
     black window should NOT say "waitress not installed".
  2. Keep the data folder on the PC's own disk (C:\TOPS_Result_Data), not in
     OneDrive / Google Drive / a USB stick or a network drive.
  3. Tell the antivirus (e.g. Windows Security -> Virus & threat protection ->
     Exclusions) to skip C:\TOPS_Result_Data and the app folder.
  4. Only one black server window: close old copies (start.bat now closes an
     old copy on port 5000 for you).
  5. On the host PC open http://127.0.0.1:5000 ; other devices use the
     address shown in Settings & network. A weak WiFi signal or a phone
     hotspot shared by many people is slow — a router is better.
  6. Close other heavy programs on the host PC; restart it now and then.

v3.9.3 — EASYPLENTY ADMIN, FORGOT PASSWORD, STAY SIGNED IN, FASTER
  Administrator account:  username  Easyplenty   password  123
    (an older "admin" account is renamed to Easyplenty with password 123 the
    first time this version starts; all its work is kept). Easyplenty's
    security question is "What is your name?" (answer: Aduke) — change it in
    My Account.
  Forgot password (sign-in page -> "Forgot password?"), for everybody:
    type your username -> answer your security question -> type a new
    password -> you are signed in straight away. Capitals and spaces in the
    answer do not matter. 5 wrong answers lock that account's reset for 15
    minutes. An account without a question must ask the Admin / HOD to reset
    it from Staff accounts.
  Security question: chosen when creating an account; set or change it in
    My Account (a reminder shows on the Dashboard until it is set).
  Stay signed in: you remain signed in on that device (up to 90 days) until
    you press Logout. A new account is signed in straight after creating it.
  Faster: pages are sent compressed (5–11 times smaller over WiFi / LAN) and
    settings are read once per page.

v3.9.4 — FAST CURRICULUM, STEP-BY-STEP ALLOCATION, BROADSHEET FROM MATRIC & TOTAL
  Curriculum (Course Allocation -> Curriculum):
    Opens at once. Choose First Semester or Second Semester at the top: it
    shows that semester for ND I, ND II, HND I and HND II together, each class
    under its own heading with its course count, credit units and contact
    hours. Click ND I / ND II / HND I / HND II to show one class only.
    The NBTE PDF is read only once, when you upload it (uploading is also
    about twice as fast). After updating, the very first opening may take a
    moment once while older uploads are prepared; then it is instant.
  Course Allocation -> "Step by step" (opens first for HOD / Admin / Examiner):
    Choose the session and semester, then go class by class:
      ND I -> ND II -> HND I -> HND II   (First Semester, then Second).
    Every course of that class comes from the curriculum. Choose the lecturer
    beside each course; a course with a practical (P) has a second box for a
    practical lecturer. Leave it as "same lecturer does the practical" and
    that lecturer takes the practical too — the lecturer is told on the
    Dashboard and in My courses ("You also take the practical of ..."), and
    "By class" / the PDF show "(same lecturer)" under Practical by.
    Press "Save & next" — a class is ticked ✓ when every course has a
    lecturer, and the bar shows how much of the semester is done.
    General Studies (GNS) courses are optional there. "Load so far" shows
    each lecturer's courses, CH and CU. Publish as before.
  Detail Result Sheet -> "Produce it from Matric No & Total" (HOD / Admin /
  Examiner) — another way to produce the broadsheet:
    Choose Session (type it if it is new), Semester, Class and Mode, press
    Show, then upload ONE of these:
      1. one Excel sheet: Matric No | Name | CEC 101 | CEC 103 | ... with the
         total under each course code (blank = not taken, ABS = absent).
         "Blank Excel" gives you this sheet with the class's courses and
         students already in it;
      2. one workbook with a worksheet per course (worksheet named CEC 101 ...)
         each with Matric No | Total;
      3. a file per course (CEC 101.xlsx ...; Excel, CSV, Word or PDF) with
         Matric No | Total — choose many files or a whole folder.
    The totals are kept as approved results (folder "Broadsheet upload — ...")
    and the page shows Ready with the Detail Result Sheet, Summary and Course
    Statistics (PDF / Word / Excel). Uploading again replaces the earlier
    upload. A course whose lecturer's result is already approved is kept.

v3.9.5 — LIGHTER CURRICULUM PAGE, LECTURERS LIST WITH DESIGNATION
  Curriculum page: less than half the size it was (the NBTE "Content" box on
    each row is now one shared list instead of ~100 options repeated on every
    row), so it opens about twice as fast in the browser. Older uploads are
    prepared in the background when the app starts — the page never waits for
    a PDF. Only the newest upload of ND and of HND is used.
  Lecturers list upload: an Excel with Name | Designation (or a name followed
    by "HOD" on a line) now sets the designation too; uploading the same list
    again never doubles anybody.
  HOD, Examiner and Admin see the whole Course Allocation, Time Table and
    Project Supervision / Project Allocation at any time (even before Publish)
    and can export them to PDF, Word and Excel. Lecturers see them after
    Publish.

v3.9.6 — DELETE LECTURER, ONE ND + ONE HND CURRICULUM, "+ NEW SESSION" EVERYWHERE
  Lecturers list: every name has a 🗑 Delete button. A lecturer with course
    allocations: those allocations are removed too (the courses show as not
    allocated in "Step by step" so you can give them to someone else). To keep
    a name on old allocations, untick Active instead.
  Curriculum: only ONE upload of ND and ONE of HND is kept — the newest.
    Older uploads (and their PDF files) are removed automatically when the app
    starts and whenever you upload again. The bar shows just:
      ND curriculum:  PDF  Word  Excel  📄 Original
      HND curriculum: PDF  Word  Excel  📄 Original
  Sessions: every Session box (Course Allocation, Time Table, Project
    Supervision / Allocation / Topics, Detail Result Sheet, Reports, Student
    Register, Broadsheet, New result sheet, Collate ...) lists every session the
    app knows. HOD / Examiner / Admin: choose "+ New session…" at the bottom of
    any Session list, type it (e.g. 2026/2027) and it is created at once and
    appears in every Session box. Lecturers pick from the list or type it.

v4.0 — BROADSHEET RECHECKED AGAINST THE OFFICIAL SHEETS, STUDENT PORTAL, RESET, STORAGE, SAVED BROADSHEETS
  Broadsheet (Detail Result Sheet) — checked figure by figure against the official sheets (ND I first and
  second semester, ND II first semester and the ND II graduation sheet, Part Time, plus the Full Time sheet):
    * a CORE course of the class that a student did not register is outstanding (listed in REMARKS) until it
      is passed; an elective that was not registered is not;
    * outstanding courses are listed core first, newest semester first, failed before not registered;
    * WARNING only on First Semester sheets: CGPA below 2.00 (Full Time) / 1.95 (Part Time);
      WITHDRAWN at the end of the session (Second Semester) when the CGPA is below 1.75 — all editable
      under Rules on the Detail Result Sheet page;
    * ND II / HND II Second Semester = GRADUATION DETAIL RESULT SHEET: the remark is the class
      (UPPER CREDIT / LOWER CREDIT / PASS); a student who still owes core courses gets "Core-N;" (N = core
      units owed) and the list, and counts as RERUNNER; summary UPPER CREDIT, LOWER CREDIT, PASS, RERUNNER;
    * names print as "SURNAME, Other Names"; part-time sheets read ND-PT(Civil Engineering) and ND-PT 1;
      other courses print as "CEC101 72AB"; page 1 lists the other courses too; 22 students a page;
      summary rows that are 0 are left out;
    * uploaded totals above 85 (Matric & Total, Collate) are kept exactly as given.
  Saved broadsheets: on a Ready sheet press "💾 Save this broadsheet" (add a note if you like). The
    Detail, Summary and Course Statistics are kept in PDF, Word and Excel exactly as they were, listed under
    "Saved broadsheets" on the same page — download any of them later, or 🗑 delete when no longer needed.
  Student portal:
    * students sign in on the normal sign-in page with their MATRIC NUMBER and the first password 123
      (they must choose their own straight away). Every student in the Student Register can sign in;
    * they fill their details (phone, e-mail, address, state, LGA, next of kin, JAMB number ...), upload a
      passport photograph and documents (PDF / JPG / PNG, up to 5 MB) and delete their own documents;
      a correction of the NAME is sent to the HOD / Examiner / Admin to approve;
    * they see their own APPROVED results of the semesters you RELEASE (Students -> Release results), with
      GPA / CGPA, and download them in PDF, Word or Excel. A released semester is SAVED on the student's
      dashboard and stays there for good with every earlier semester (a new release, or deleting /
      resetting result sheets, never removes it); results approved later are added, corrections update it
      ("↻ Update" copies corrected results again);
    * "Student: forgot password?" on the sign-in page sends a request; the HOD / Examiner / Admin presses
      "Reset to 123" (Students page);
    * the open "check result by matric number" is closed — results only after signing in.
  Students page (HOD / Examiner / Admin, with a count in the menu): every change (old -> new, when),
    approve / reject name corrections, reset passwords, each student's details, passport, documents and
    history; export the student records and the changes list in PDF, Word and Excel.
  Settings -> Reset (Admin): tick what to clear (results, allocation, time tables, projects, curriculum,
    students, saved broadsheets, staff accounts, activity log — or everything), type RESET. A full backup is
    made first, so it can be put back from Backup & Restore -> Automatic backups. Easyplenty and the
    institution settings are always kept.
  Settings -> Storage & files (Admin): every place files are kept, with sizes — automatic backups,
    curriculum PDFs, signatures, student passports and documents, saved broadsheets, temporary upload files,
    the logo — tick and delete, or delete a whole area.

v4.1 — UNFINISHED WORK IS NEVER LOST
  On every page where you type or choose things (Course Allocation, Curriculum, Lecturers, Time Table,
  Projects, Students, Detail Result Sheet rules, Settings, the student's details ...), what you do is kept
  as you go — on the host PC and in the browser — even if you leave the page, refresh, close the browser
  or continue on another computer. It stays a DRAFT until you press Save:
    * come back to the page and a green bar says "Your unfinished work was brought back" — press
      "💾 Save it now" or "✖ Discard it"; you are put back at the same place on the page;
    * the gold "✏ Unfinished work" button (bottom right of every page) lists every page you left
      half-done — click one to go straight back to it;
    * once you press Save, the draft disappears everywhere.
  Example: halfway through "Step by step" Course Allocation you notice a lecturer is missing — go to
  Lecturers, add the name, come back: all your choices are still there and the new name is in the lists.
  Even quicker: choose "+ Add a new lecturer…" at the bottom of any lecturer drop-down (Course Allocation,
  Project Supervision, Project Allocation), type the name — it is added to the Lecturers list and chosen at
  once, without leaving the page. (Result sheets already save themselves automatically, as before.)

v4.2 — SERVICE COURSES (courses we teach to other departments)
  Curriculum -> "🤝 Service courses" panel (choose First or Second Semester at its top): one block for each
  class — ND I, ND II (ND) and HND I, HND II (HND). Each block lists that class's service courses (code,
  title, department served, CU, CH, P) with 🗑 to remove one, and its own "+ Add to ND I / ND II / HND I /
  HND II" row: course code, title, the department served (e.g. Mechanical Engineering), CU, CH and P.
    * Service courses are NOT part of the Civil Engineering curriculum. They are kept semester by semester
      and come back every session until you change or delete them (Curriculum table -> "🤝 Service courses"
      tab, for the chosen semester).
    * Course Allocation -> Step by step: after ND I, ND II, HND I and HND II comes "🤝 Service courses",
      with every service course of that semester ("for ND I Mechanical Engineering"), a lecturer drop-down
      and a practical lecturer — exactly like the other classes.
    * The allocation documents (PDF / Word / Excel) show each served class, e.g. ND 1 MECHANICAL ENGINEERING.
    * A result sheet of a service course is never a column of the Civil broadsheet.
    * "🤝 Service courses" is always the last step of Step by step — even before any exists — with its own
      "+ Add a service course" box, so you can add them before or after allocating the other classes. When
      the Civil classes are finished, the app asks whether we teach any course to another department.
    * The lecturer sees it in ⭐ My courses ("🤝 Service course — for ND I Mechanical Engineering") and can
      start its result sheet from there.
    * Time Table: every class we serve gets its own grid (e.g. ND 1 Mechanical Engineering), filled with the
      service courses, their lecturers and venues; it prints with the others.

v4.3 — EACH LECTURER'S COURSES ARE FOUND FROM THE FULL NAME (My Account)
  Every name on the Lecturers list (typed, uploaded or from an imported allocation document) is linked
  automatically to the app account with the same FULL NAME in My Account — so each lecturer sees their
  own courses in ⭐ My courses, on New result sheet, their time table and project students, without the
  HOD linking anybody.
    * Titles (Engr., Mr., Mrs., Dr. ...), word order, capitals and hyphens do not matter, and initials
      count: "Engr. S. Salaudeen" = "Sikiru Salaudeen"; "Mr. Salaudeen Lukman Adeleke" = "Adeleke Lukman
      Salaudeen"; but "Salaudeen Lukman" is never taken for "Salaudeen Sikiru".
    * It happens when a lecturer signs in, when a full name is changed in My Account, when an account is
      created, and whenever names are added or imported.
    * When two accounts fit one name equally, nothing is guessed: the Dashboard of the HOD / Examiner /
      Admin shows "names fit more than one account — Decide now", and the Lecturers page lists them to
      confirm who is who.
    * A link chosen by hand on the Lecturers page (✎ by hand) is kept; choose "↻ automatic" to let the app
      decide again.

v4.4 — RESULTS IN PDF / WORD / EXCEL, TYPED SCORES, AND EXAM QUESTIONS
  Results
    * New result sheet -> "What are you giving the app?":
        - Raw scores (as before);
        - A finished result — PDF, Word or Excel: the app reads every student's CA / TEST / CBT / PBT and
          makes the result exactly as if it had been prepared in the app (same heading, columns, totals
          worked out, grades). The file you sent is kept, dated, in the folder "Results uploaded by
          lecturer", and the sheet says "📎 Uploaded by the lecturer as Word · date";
        - Type the scores: the class is listed from the Student Register (Full Time / Part Time, ND / HND),
          with the carry-over students of the course if ticked — just type CA / TEST / CBT / PBT.
    * The HOD / Examiner / Admin receive both: the result in the app and "📎 Original" (the lecturer's file),
      and can download "Matric + Total" for the broadsheet.
  Exam Questions (🖊 in the side menu)
    * Lecturers: every course allocated to you this semester — ✏ Prepare the questions. Type them
      (1. (a) (i) …) or upload your Word / PDF paper. The app writes the department heading (institution,
      School, Department, "FIRST SEMESTER EXAMINATION FOR 2026/2027 SESSION", Course / Code, Level /
      COURSE UNITS), the Instruction and Time Allowed, and the marks on every part.
    * The marks follow the course units (Settings -> Exam paper rules, or Exam Questions -> ⚙ Exam paper
      rules): 3 units — 7 printed, answer 5, 12 marks each, 3 Hours; 2 units — 6 printed, answer 4,
      15 marks each, 2 Hours. Marks the lecturer gave are kept when they add up; otherwise they are shared.
    * The question paper never goes beyond TWO A4 pages — when it is longer, the font is made smaller.
    * MODEL SOLUTIONS & MARKING GUIDE: an answer box for every part. A part left empty is printed as an
      outline with its marks and answer lines, so every paper always has a full marking guide.
    * Submit -> the HOD / Examiner / Admin see every course of the semester (Not started / Draft /
      Submitted / Returned / Approved), Review it, Approve or Return with a comment, and print or export the
      paper and its marking guide in PDF, Word and Excel. "Collate approved papers" puts all the approved
      papers of a class (or of the whole semester) in one document, each starting on a new page.
    * Uploaded diagrams/figures are not copied into the remade paper — the original file stays with the
      paper ("Download the original"). Students never see exam papers.

v4.5 — QUESTION BANK: KEEP, REARRANGE AND REUSE EXAM QUESTIONS
  * 📚 Question bank (Exam Questions -> Question bank): every paper is kept for good, by course, session and
    semester — open, print or download any year's paper and marking guide in PDF / Word / Excel.
    A lecturer sees and reuses only HIS OWN papers; the Admin sees and can reuse every paper.
  * ＋ Add an old paper (optional): a paper set before this app — upload Word / PDF or type it — under its
    session and semester. It goes into the bank only (never to the HOD's list of the semester).
  * ↕ Rearrange the questions (on the paper): type the new number beside a question — 1 -> 6, 2 -> 7 … The
    moved questions go exactly there, the others fill the free places in their old order; tick "remove" to
    drop one. The marking-guide answers move with their questions.
  * ♻ Build from past papers: tick as many past papers as you want, then type the new question number beside
    any whole question, part (a) or sub-part (i) you want. Items given the same number are joined into one
    question. The labels (a) (b), (i) (ii) are made again, the marks are shared by the course units, the
    two-page rule applies, and the answers come into the marking guide.

v4.6 — FRESHERS UPLOAD, ALL PAST PAPERS, FULL PREVIEW
  * Student Register -> 🎓 Upload new students (freshers) — HOD / Examiner / Admin only. Choose just the
    Session, Level (ND I / HND I / ND II / HND II) and Full Time / Part Time, and upload the list (Excel,
    Word, CSV or PDF with Matric No. and Name; "⬇ Blank list (Excel)" gives the form). Any matric format is
    accepted. Every lecturer then gets the students in New result sheet -> "Type the scores" just by choosing
    the session and level — nobody types the students again.
  * Build from past papers: every past paper of the course is shown (no limit) — "Tick all" / "Untick all".
  * The preview on the paper's page now shows the paper as it prints: logo, institution, School, Department,
    examination line, Course / Code, Level / COURSE UNITS, Instruction and Time Allowed, and the marks of every
    question and part. "Marking guide" and "Marks" tabs show the guide and the marks of every part with the
    total for each question (e.g. answer 5 × 12 marks = 60).

v4.7 — SEMESTER RESULTS FROM BROADSHEETS (Success Failure Rate -> 🎓 Semester results)
  * Upload one or more detail broadsheet PDFs (one semester, two, or all four). The app reads every student:
    each course score and grade, the OTHER COURSES (carry-overs like "CEC101 72AB"), TNU / TCP / GPA,
    cumulative TNU / TCP / CGPA and the remark — exactly as on the broadsheet.
  * SEMESTER RESULT for each student (not a statement): the student's details are CAPITAL and very bold lines
    (MATRIC NO, NAME, PROGRAMME, LEVEL), not a table. PDF / Word / Excel, for all students (each starts on a new
    page) or one student — all semesters together, or each semester on its own paper.
  * 📤 Send to students: the results show on the students' dashboards at once. The sender chooses "Add only
    what is missing" (results already in the app are kept) or "Replace". Every send is listed and can be
    cancelled (✖ Cancel this send) — replaced results are put back. Students from the broadsheets are added to
    the Student Register so they can sign in.
  * Students decide: on My results they download all semesters together, each semester separately, or just
    one semester — in the same SEMESTER RESULT layout. Other courses are marked "other course".
  * The broadsheets uploaded under "From broadsheet(s) PDF" are used here too.

v4.8 — REUSE ANOTHER SESSION (just change the session)
  * Course Allocation, Time Table and Project Allocation each have "♻ Reuse another session" (HOD / Examiner /
    Admin). Pick the session to copy from; tick "Both semesters" or copy only this one. A new, empty session
    shows the box open.
  * The copy comes in as a DRAFT — check it, change what is different, then Publish. When the new session
    already has some work, you decide: "Only fill what is empty" or "Replace what is there".
  * Course Allocation: every lecturer, course, class, practical and service course, with the notice, HOD name
    and reference (the session in the reference is changed). After the copy a box lists what to check:
    a lecturer no longer active (kept — change only if you want), and any course with nobody (e.g. its
    lecturer was deleted) — choose a lecturer. "✓ I have checked it" hides the box.
  * Time Table: every class grid — days, periods, courses and venues; each period's lecturers follow the NEW
    Course Allocation (changes are listed). Reuse the Course Allocation first.
  * Project Allocation: "♻ Share the new students the same way" — the same supervisors and the same way of
    sharing (by results / matric / random, 1-1 …) as that session, for the new HND I / ND I students. You see
    the preview first (inactive supervisors are pointed out); nothing is saved until you press Start.
  * Service courses and venues are kept as they are (they belong to no session).

v4.9 — EXAM QUESTIONS: THE DEPARTMENT'S ARRANGEMENT, NORMAL MATHEMATICS, DRAWINGS, LIVE PREVIEW
  * Reads every way lecturers type: 4.(a).Explain, ( b). State, a. b. c., (i). — and removes the full stops,
    hyphens and brackets that are not needed (". Explain" -> "Explain"); "10marks" lines are not printed.
  * The lecturer's own heading / notes before a group of questions (e.g. "Calculation questions on …",
    "Use … to solve the following questions", a formula, "Where: …") are kept above those questions; the
    questions go on counting (5, 6 … 10 — not 1 again) and "the following questions" becomes
    "Questions 5 to 10".
  * Normal mathematics everywhere (paper, guide, preview, Word, Excel): N_c -> Nc with the c lowered, \gamma -> γ,
    \frac{1}{2} -> ½, x^2 -> x², kN/m2 -> kN/m², \sqrt, ×, ≤ … ; the "where:" list in two columns; values written
    one per line ("Cohesion = 20 kN/m²", "(N_c = 25.1)") are set in neat rows "c = 20 kN/m²;  γ = 18 kN/m³" /
    "Nc = 25.1;  Nq = 12.7;  Nγ = 9.7" (the words take the symbol from the "where:" list).
  * Instruction line + "All questions carry equal marks." with Time Allowed on the right, as in the sample.
  * Marks: when theory and calculation are in one question, the calculation gets the bigger marks.
  * Drawings: pictures in an uploaded Word paper and drawings in a PDF paper are placed in their questions
    ([Figure 1] marks the place). For a typed paper: "✏ Drawing / diagram" — choose the picture and press
    "Put it where the cursor is".
  * Preview while typing (question paper, marking guide and marks) — before anything is saved.
  * Marking guide: QUESTION 1 / (a) / (i) (2 marks) … — no repeated "Q1 (a)(i)".
  * Rearrange: "🗑 Remove all questions", and "↶ Undo" brings back the questions after Remove all,
    Rearrange or Build from past papers.

v5.0 — CBT (OBJECTIVE) QUESTIONS — Exam Questions -> 🖥 CBT
  * Sub-tabs in Exam Questions: 📝 Theory and 🖥 CBT (objective).
  * Lecturer, for each allocated course:
      - Upload PDF, Word or Excel — headings in the file are not needed (they are ignored), and an answer-key
        page is not used. Each question with options (a)–(d) and "Answer: b"; or the department's CBT Excel
        (Q / A / A / A / A with TRUE); or an Excel table Question | A | B | C | D | Answer.
      - Paste / type many at once in the same way, or type them one by one (manual input): the question,
        options (a)–(d), tick the correct one, a drawing if needed; ＋ add blank questions, 🗑 remove one,
        Remove all + Undo; ♻ add questions from his past CBT papers (the Admin: any paper).
      - The app checks every question (4 options, a correct answer, no empty / repeated option or question)
        and shows the count (expected 120 or more — HOD / Examiner / Admin can change the number).
      - Preview exactly as the CBT Excel, then Submit.
  * The CBT Excel — the department's arrangement exactly:
        row 1: COURSE TITLE      LEVEL (CODE)     e.g. STRUCTURAL MECHANICS      ND 1 CIVIL ENGINEERING (CEC 101)
        then Q, A, A, A, A for every question, TRUE in column G on the correct option (wherever it is),
        column widths A 5, B 95, G 8 — and the file is always named by the course code: "CEC 101.xlsx".
  * HOD / Examiner / Admin: every course's status, Approve / Return with a comment, download the CBT Excel,
    PDF or Word (with the answer key), and Collate a class: one zip with "CEC 101.xlsx", "CEC 103.xlsx" …
  * PREVIEW FIRST, for both Theory (PBT) and CBT: nothing is saved until the lecturer has seen it.
      - Theory: an uploaded Word / PDF paper is read into the box and the live preview (with its drawings);
        it is kept only when 💾 Save is pressed.
      - CBT: "👁 Read and preview" shows every question read from the file or the pasted text exactly as the
        CBT Excel; then "＋ Add them", "⟲ Replace my questions with them" or "✖ Discard". The CBT Excel
        preview under the questions also changes as you type ("changed — not saved yet").
  * The CBT Excel has no (a) (b) (c) (d): after each A only the option text (TRUE on the correct one).

v5.1 — 📁 SAVED WORK (Exam Questions -> 📁 Saved work) + CBT collation
  * A folder for all saved exam papers:  📁 Saved work  →  📝 Theory  and  🖥 CBT  (kept apart).
    Every paper is filed there automatically. A lecturer sees his own papers; HOD / Examiner / Admin see all.
  * Files: 👁 Preview (theory: paper, marking guide and marks; CBT: exactly as the CBT Excel), ✏ Edit (the
    normal editor), ✎ Rename, ➜ Move, ⧉ Copy, download (PDF / Word / Excel / CBT Excel), 🔍 Find.
  * Folders: ＋ New folder (folders inside folders), ✎ Rename, ➜ Move, ⧉ Copy (with everything inside),
    🗑 Delete (what was inside moves up one level — no paper is lost).
  * A COPY is your own working file: it opens in the same editor, is never sent to the HOD / Examiner and is
    never collated. Only copies can be deleted; the real paper of a course stays with the course.
  * CBT works like theory: each lecturer prepares the CBT questions of his allocated courses and submits them;
    HOD / Examiner / Admin approve or return, and collate — the CBT Excel files (CEC 101.xlsx …) in a zip, or
    now every approved course in ONE PDF (with or without the answers) to print and check.
  * A CBT paper with no questions cannot be submitted.

v5.2 — PRIVATE ADMIN, STAFF ACCESS, HOD SEES ONLY WHAT IS SENT
  * Staff passwords: at least 4 characters (was 6).
  * The Admin is private: no staff account (HOD, Examiner, Lecturer) and no student sees that there is an Admin —
    not in Staff accounts, the Activity log, staff pick-lists, comments, messages or page wording. Anything the
    Admin did shows as "the Department". The HOD's menu section is now called "Management".
  * Staff accounts -> 🔐 Who may see and use (Admin only): tick the staff who may open Broadsheet & GPA and
    Detail Result Sheet. Unticked staff do not see them in the menu and cannot open them. Until the Admin saves
    this the first time, everybody keeps both (as before). The Admin always has both.
  * Results: the HOD and the Examiner no longer see other lecturers' DRAFT results — a result appears to them
    only after the lecturer sends it (Submit). This holds for the Review inbox, Load Saved Work, Comments,
    backups, the Detail Result Sheet and the reports.
  * The Admin still sees every result, drafts included, exports them, and has "⧉ Make a copy" on any
    lecturer's result: the copy goes into the Admin's own results as a draft; the lecturer's result is unchanged.

v5.3 — ONE "FORGOT PASSWORD?", ACCOUNT APPROVAL, ONE OF EACH ROLE
  * The sign-in page has one "Forgot password?" link. Type a username (staff: answer the security question and
    set a new password) or a matric number (students: a reset request goes to the HOD / Examiner).
  * "Create a lecturer account" now waits for approval: the account cannot sign in until the HOD or the Admin
    approves it in Staff accounts -> ⏳ Waiting for approval (with the role to give), or rejects it.
    The menu shows how many are waiting. Accounts the HOD / Admin create themselves are active at once.
  * New role: Project Coordinator (works as a lecturer + manages the project topics / allocation).
  * Only ONE Admin, ONE HOD, ONE Examiner and ONE Project Coordinator. Giving one of these roles to somebody
    makes the person who had it a Lecturer (the app says so).
  * Who gives roles: the Admin gives every role (HOD, Examiner, Coordinator, Lecturer); the HOD gives Examiner,
    Project Coordinator and Lecturer. The HOD cannot change the HOD or Admin account.
  * The Project Coordinator chosen in Project Supervision and the Coordinator account are the same person.
    On the first start of 5.3, the last coordinator appointed becomes the Project Coordinator account.

v5.4 — STUDENTS CONFIRM THEIR NAME AT FIRST SIGN-IN
  * A student signing in for the first time (password 123), or after the password was reset to 123, must type
    his / her FULL NAME. It must match the name the department has for that matric number (any order, any
    capitals, commas ignored — but every name, not just one). A wrong name denies the sign-in.
  * 3 wrong names lock that matric number for 15 minutes; every wrong name is shown to the HOD / Examiner in
    Students (changes) as "WRONG NAME at first sign-in — denied", with the name that was typed.
  * Once the student has chosen his own password, the name is not asked again.

v5.5 — NEW SIGN-IN PAGE (Staff / Student switch)
  * 👨‍🏫 Staff | 🎓 Student switch at the top. Staff: "Username", with 🔑 Forgot password? | 👤＋ Create lecturer
    account. Student: "Matric number" (e.g. 23PCE001), a short "First time? password 123 …" tip and
    🔑 Forgot password? only. The page remembers the last side used on that phone / PC.

v5.6 — 📢 ADVERTS (Admin only: Management -> 📢 Adverts)
  * Sign-in page: a sliding advert strip under the yellow header (staff and students see it).
  * Staff pages: the same sliding strip under the top bar (only the Admin can switch adverts off). Never on Exam Questions,
    CBT, result sheets, broadsheets, the Detail Result Sheet, or anything printed / downloaded.
  * Student portal: an advert card at the top with WhatsApp and Call buttons (a different advert each visit).
  * A short line under "Powered by" in the staff menu.
  * Starting adverts (edit freely): Need a website / school portal or result app / CBT exam app / supermarket or
    shop app / mobile app? Contact Easyplenty. WhatsApp 07015583317 is added by itself.
  * The Admin adds, edits, switches off or deletes adverts, chooses where each shows, sets From / To dates,
    changes the WhatsApp number, or switches all adverts off.

=====================================================================================================
v3.0 — THE APP NOW BEARS VERSION 3.0
  * Same app as the last build (everything up to the 📢 Adverts above); only the version name changed to 3.0
    (title bar, installer, Windows file details, backups). Installing 3.0 over an older build keeps all data.
=====================================================================================================

v3.1 — RERUN RULE, HOD / EXAMINER / ADMIN EXPORTS, SIGNATURES
  * RERUN now means: the matric year is BELOW the year most of the class has. A class where everybody has
    the same year (e.g. all 24HSW…) has no rerun, and Passed / Failed / Pass rate count everybody.
  * On a result sent to them, the HOD, Examiner and Admin see everything on screen (CA, TEST, CBT, PBT, Total,
    Grade) and get an export box:
      📊 Matric + Total (Excel)
      📄 Full result with HOD signature — PDF / Word / Excel / Print: all scores, no grade, the lecturer's
         signature and the HOD's signature + date (before or after approval; also when the Examiner or the
         Admin exports it — the HOD line always carries the HOD's own signature).
  * Lecturers export their own results any time; their signature is on it even before sending (today's date
    until sent, then the date sent). The HOD line on the lecturer's export fills only after HOD approval.
    A lecturer without a signature is reminded to upload it.

v3.2 — NO APPROVAL STEP: SENT = FINAL
  * A result is final as soon as the lecturer presses "📤 Send to HOD". No Approve / Return any more; the
    HOD, Examiner and Admin view, export and COMMENT on it.
  * The students see a sent result at once (no release needed).
  * "✏ Correct and resend" on a sent result opens a copy; when the lecturer sends it, it REPLACES the earlier
    one automatically (same course, level, programme, semester, session) — HOD list, broadsheet, Success
    Failure Rate and the students' view all follow the new one. A student taken off the corrected list is
    removed from the students' view for that course. Starting "New result sheet" for a course already sent
    does the same.
  * "📥 Received results" (was Review inbox): every allocated course of the session / semester with its
    lecturer — ✅ Received (date) or ⏳ Not yet sent — and "Other results" for courses not in the allocation.
  * On upgrade: results waiting for review become sent; returned ones go back to drafts; if a course was sent
    twice, the newer copy stays and the older one is marked "Replaced".

v3.3 — 📍 LIVE ATTENDANCE AND ✍ LIVE TEST (menu: Live class; students: 📍 Attendance & ✍ Tests)
  * Students use their phones on the same Wi-Fi as the PC (department Wi-Fi, a room router or a hotspot).
  * Attendance: the lecturer starts it for his course; a 4-digit code + QR shows on the screen and changes every
    30 seconds; students type it (or scan the QR); the list fills in live; the lecturer can tick a student by
    hand and closes it. The record (each date, present, %) is kept — Excel / PDF / Print when it is needed.
  * Live test: Objective (app marks), Fill in the gap (app marks; several answers: gradient / slope) and Write
    the answer (lecturer marks). Questions and options in a different order for each student, one attempt, a
    timer, answers saved as they go, submitted by itself when time is up; "left the page" warnings. The
    lecturer sees joined / writing / submitted and scores live, ends the test, marks written answers, exports
    Excel / Print, and can put the scores (scaled to the TEST mark) into his result sheet.
  * Students see their score straight away OR when the lecturer releases it (his choice per test), with the
    corrections if he ticks "Show corrections". Saved CBT questions can be reused in a test.
  * New package for the QR code: segno (in requirements.txt).

v3.4 — TEST MONITORING (switching tab / minimizing + face check) AND RULES FIRST
  * Each test has 🛡 Strict (on by default) and 📷 Face check (off by default) — the lecturer decides.
  * Strict: leaving the test page (another tab / app, minimizing, screen off) -> "Warning 1 of 2", then the
    final warning, and the 3rd time the test is SUBMITTED AUTOMATICALLY.
  * Face check (phone camera): no face, or more than one face, counts as a warning in the same count; a small
    photo is kept for the lecturer. Camera switched off / blocked also counts.
  * The reason is shown to the lecturer (live screen, "why?" with times and photos) and to the student
    (e.g. "Auto-submitted at 10:14 after 3 warnings: left the test page 2×, no face seen on the camera 1×").
  * Students read the rules and tick "I have read and I agree" before every test and before marking
    attendance (also from the QR). The HOD / Admin can edit the rules in Live class.
  * SECURE PAGE for the camera: the app now also runs on https://<this PC>:5443 (its own certificate, made the
    first time). Each phone shows "Your connection is not private" once: tap Advanced -> Proceed, then sign in.
    The installer opens port 5443 in the Windows Firewall. New packages: cheroot, cryptography.
  * Fix: when start.bat runs the app directly, the start-up checks now all run before the server starts.

==== v3.5 ====
* Live test: a course can have many tests in a semester. Live class -> "📊 Semester test (average)":
  each student's score in every test, and the average = total of the tests ÷ number of tests
  (a test the student missed counts as 0). Untick a test to leave it out. Excel / PDF / Print.
  "Put the average in my result sheet (TEST column)" — only when the lecturer presses it.
* Attendance stays separate and changes nothing. Attendance record -> "📋 Result with attendance":
  Matric, Name, Total, Grade and Attendance % side by side, for printing or Excel / PDF only.

==== v3.6 ====
* Type the scores in Tab 1 — no Word / Excel file needed.
  New result sheet -> "✍ Type PBT only": pick your allocated course; the class comes from the Student Register
  (and the carry-over students). Tab 1 opens with an empty sheet: type each student's PBT and Save. The formula works
  out CA / TEST / CBT exactly like an imported file; then Step 2, Step 3, Results and Load Saved Work as usual.
* The typing table has two ways: "✍ PBT only" or "⌨ Type everything" (CA / TEST / CBT / PBT, the TOTAL works itself out).
  ＋ Add a student, ✕ to take one off, Enter goes down the column, an empty PBT = absent.
* "📥 Bring in my live tests": tick the tests held for the course; each student's average goes into the TEST boxes
  (a missed test counts as 0). In "PBT only" the sheet then uses a separate TEST; CA and CBT still come from the PBT.
* Importing from Word / Excel / PDF works exactly as before.

==== v3.7 ====
* 🎚 Features (Admin only): switch each feature on or off — Notifications, Result deadlines, QR verification,
  Student complaints, Course materials, Assignments, Charts and Live class. A feature that is off disappears for
  everybody; nothing saved is deleted.
* 🔔 Notifications for staff and students: result sent (HOD / Examiner / Admin and the students), comments and
  replies, new staff account waiting, live test opened, complaints, new material, new assignment, marks, reminders.
* 📅 Result deadlines: in 📥 Received results the HOD / Admin sets the due date; every lecturer is told. Each
  allocated course shows ✅ Received / ✏ In draft / ⏳ Not started, late ones in red; ⏰ Remind (one or everyone).
  Lecturers see the due date and their courses not sent on the Dashboard.
* 🔳 QR verification: sent results, students' statements of result and transcripts (PDF) carry a QR code and a code.
  Scanning it (or typing the code at http://<this PC>:5000/v) shows the real scores from the app — no sign-in needed.
  An old printout of a corrected result says "OLD copy". Admin can set the address used in the QR (Features page).
* ⚑ Student complaints: a student presses ⚑ beside a course in My results; the lecturer who sent it and the HOD reply
  and mark it solved. Sidebar "Student complaints" shows how many are waiting.
* 📚 Materials & assignments: lecturers upload notes for a class and set assignments with a due date; students download
  and upload their work in "📚 My courses"; the lecturer marks, downloads all as ZIP, and can put the average of the
  assignments into the CA column (only when he presses it; not submitted = 0).
* 📈 Charts (HOD / Examiner / Admin): pass rate by level, course and lecturer, grade spread, last session compared.
* Files of materials and assignments are kept in the data folder under "classroom" (C:\TOPS_Result_Data\classroom).
  Copy that folder too when you move the app to another PC.
* ✍ Lecturer's signature: always on the result — on screen (under the Results table), on every printout (PDF, Word,
  and now Excel too, bigger than before) and on the QR verification page. Before sending, the date is today's date;
  when he sends to the HOD, the date becomes the send date and stays. The signature is kept with the sent result,
  so a later change of signature never changes results already sent. A missing signature shows a red warning.

==== v3.8 ====
* 📦 Export all (HOD, Examiner, Admin): in 📥 Received results choose the class (or all classes), PDF / Word / Excel,
  as described below. Every sent result of the semester comes out in curriculum order, each course on its own page,
  with the lecturer's and HOD's signatures (no grade) and, on PDF, each result's own QR code. The first page lists
  every curriculum course: Included (with the lecturer) or NOT SENT YET. Results not in the curriculum come last as
  "other results" (untick to leave them out). An old copy that was corrected and resent is never used.
  Three ways: Each course separately (one file per course — Chrome / Edge ask which folder to save them in, other
  browsers put them in Downloads) · All in one file · ZIP. Separate files are named in curriculum order:
  00 Contents.pdf, 01 CEC 415 HND II.pdf, 02 …

==== v3.9 ====
* 📍 Live class → "📚 Materials & where we stopped": upload notes (PDF, PowerPoint, Word…) for a course right in
  Live class (the students of the class see them in "📚 My courses" too).
* 📌 Where we stopped: after each class the lecturer saves where the class stopped (page / slide / section, topic and a
  note for next class). Live class then shows "Continue from Page 23 — Superelevation (last class …)", and the
  material page keeps the Class record (what was taught each day).
* ✍ Create test from the material — offline, no internet: choose the pages (From … To …), how many objective and
  fill-in-the-gap questions and the time. The app reads those pages and writes the questions with their answers
  (objective options taken from the material: numbers with numbers, terms with terms). The test opens in the editor:
  check every question, change or delete any, then Start. PDF pages, PowerPoint slides and Word sections (by heading)
  can be used; a scanned copy (pictures only) cannot be read — upload the typed copy.

==== v4.0 ====
* CBT (objective) questions are given as the department's Excel file ONLY: title row, then Q / A / A / A / A rows,
  with TRUE in COLUMN C on the correct option (it was column G). The CBT Word and PDF copies and the answer key
  are removed completely (also from "Collate": one Excel file per course, in a zip). Old files with TRUE in column G
  still upload correctly.

==== v4.1 ====
* 📖 Teach: in Live class (or on the material's page) press 📖 Teach — the material opens page by page (PDF pages,
  PowerPoint slides, Word sections) with ◀ ▶, arrow keys, swipe and full screen for the projector. Every page you turn
  is SAVED BY ITSELF as "where we stopped" (one line per day in the Class record); next class opens at that page.
* Tests kept for later: on a test's page — ⬇ Save questions (Excel: Q / A rows, TRUE in column C; a gap has one A row;
  a written answer has its model answer marked W), 📥 add them to any new test, ⧉ Use again (same questions for
  another class, session or course), → Add to my CBT exam questions.
* 🧾 Exam questions from the material (material page): choose the pages and the areas to cover —
  the areas are the General Objectives of the course from the NBTE curriculum in Curriculum (or the headings of the
  material); an area with no pages shows "⚠ none in this material".
  - 🖥 CBT: objective questions (4 options) spread over the areas by size, into Exam Questions → CBT (add / replace).
  - 📝 Theory: the department's paper by course units (2 units: 6 printed, answer 4 · 3 units: 7 printed, answer 5;
    60 marks, Q1 compulsory) with (a) (b) (i) (ii) (iii) and marks — Define / State FOUR / Differentiate / Explain the
    purpose / Write short notes — and the MARKING GUIDE FILLED AUTOMATICALLY from the notes. Calculation parts and
    their solutions are added by the lecturer. A submitted or approved paper is never changed from here.

==== v4.2 ====
* The marking guide heading now reads "MARKING GUIDE AND SOLUTIONS" (PDF, Word, Excel and the preview).

==== v4.3 ====
* Theory questions from the material: "Question style" before Create —
  Simple: (a) and (b) in each question · Detailed: every question like Question 1 — (a) Define the following terms:
  (i) (ii) (iii), then (b). A question whose part of the notes has too few terms stays simple, and the lecturer is told
  which. The marking guide answers every (i) (ii) (iii).

==== v4.4 ====
* Detailed question style: choose how many roman parts go under (a) (2 to 6, up to vi) and under (b) (none, or 2 to 6).
  (b) with roman parts = "Answer the following:" (i) State FOUR … (ii) Explain the purpose of … (iii) Differentiate …
  For Question 1 and every other question; marks shared so each question keeps its total; marking guide answers
  every (i) (ii) (iii) of (a) and (b). If the notes do not have enough, the lecturer is told which question got fewer.

==== v4.5 ====
* Theory paper editor: "✍ Fill the marking guide from the notes" — every empty answer (also of questions the
  lecturer typed himself) is found in the uploaded notes of the course: definitions, lists, explanations,
  "differentiate", and calculations from the worked examples ("Example … Solution …"). The same numbers as a worked
  example give its full solution; other numbers give "Same method as Example …" with its steps, to rework with the
  question's values. Anything the notes do not cover stays empty and is listed.
* Theory from the material: "Add calculation parts from the worked examples" — the example becomes part (b) with
  its full solution in the marking guide; the calculation carries the bigger marks (8 of 12, 10 of 15).
* The editor heading reads "Marking guide and solutions".
* Fixes: "2. (a) Define … (6 marks)" on the question line keeps its marks; a generated question always has (a) and
  (b) (when the notes run out, the lecturer is told); worked-example text never leaks into theory answers.

==== v4.6 ====
* Only a COMPLETE result goes to the HOD: Send refuses while any student who wrote the exam has an empty CA, TEST,
  CBT, PBT (or PRACT when used) or Total, and lists them. A column set to 0 % is not needed; ABS stays empty.
  HOD, Examiner and Admin view every column and the grade on screen, read only (no grade on the printouts).
* RERUN: the main set is the set of the result's heading (2025/2026 HND II -> matric numbers 24…); every student
  below it (23…, 22…) is a rerunner, on every course, service courses included. If no student carries the heading's
  year, the year most students have is the main set — a whole course is never all rerunners.
* Materials & assignments: every readable file has ✍ Test / 🖥 CBT / 📝 Theory buttons, and
  "❓ How to make questions from your notes" (the full guide; printable PDF).
* 🔓 RELEASE: a sent result goes to the HOD, Examiner and Admin; the STUDENTS see it only when the HOD or Admin
  releases it — Received results -> 🔓 Release (one course) or "🔓 Release all received" (a semester / a level);
  🔒 Hold back takes it off the students' dashboards. A correction of a released result stays released. Results sent
  before v4.6 stay released.
* 👥 MY CLASSES (menu): the lecturer's allocated courses level by level, each with ONE list of students — the class
  (main set of the level in the Student Register), its rerunners (below the set, or failed the course before) and
  students he adds (a late registration; a service course's list pasted or uploaded once). Attendance % and tests
  written for every student; ⬇ Excel.
* Live class: attendance and tests start only from an ALLOCATED course. "Who can join": only the course's list
  (default) or anyone with the code. A student not on the list is refused ("This is for CEC 413 · HND II…"), the
  lecturer sees who tried and can ✓ Admit (kept on the list). Present / Absent / % are shown live. Students see only
  the tests of their own courses; materials and assignments follow the same list.
* NEW STUDENTS WITH A FORM NO.: upload them with the Form No. (freshers upload accepts a "Form No." column); they sign
  in, attend and write tests with it, and are never counted as rerunners. Student Register -> 🔗 Change Form No. ->
  Matric No. (paste pairs or upload Excel) moves everything they have to the matric number. Sending a result that
  still has Form Nos gives a reminder.

==== v4.7 ====
* Results sent BEFORE the complete-results rule with totals only: every time the app starts, the missing CA, TEST,
  CBT and PBT are filled automatically from where the lecturer already gave them — his own uploaded file (read
  again) and his other copies of the course this semester — but only when they add up to the total he sent (the
  total and grade never change). What is still missing shows "⚠ Totals only" to the HOD, and the lecturer is told
  once (🔔) to press ✏ Correct and resend; his complete result then replaces the old one.

==== v4.8 ====
* Scores print with one decimal like the desktop app — CA 14.0, TEST 12.0, CBT 8.0, PBT 6.0 — on screen, Print, PDF,
  Word and Excel, always (also after Adjust / +TOTAL). The Total is a whole number (50) and the heading shows the
  marks added once: TOTAL (+10). Rerunners stay in their own RERUNNERS table below the class.
* 📂 Load Saved Work shows only your OWN saved results — for lecturers, HOD, Examiner and Admin alike. The other
  lecturers' results are separate, in 📥 Received results. A HOD / Examiner / Admin who teaches a course prepares it
  in his own saved work and sends it like every lecturer; it then appears in Received results with the others.
* RERUNNERS heading centred above its table (PDF, Word, Excel, Print).

==== v4.9 ====
* CA, TEST, CBT, PBT and Total are printed in BOLD on Print, PDF, Word and Excel (S/N, Matric No. and Name stay
  normal), in the class table and the RERUNNERS table.
* Lecturer's signature from the first save: a lecturer with no signature yet is asked for it at the top of his
  result — ✍ sign on the screen (finger / mouse) or upload a picture. It goes on that result at once and on every
  result he saved or sent before (a result sent with a signature keeps that one). HOD, Examiner and Admin see it on
  screen and on everything they print or export.
* ⏱ AUTOMATIC SIGN-OUT: anyone signed in (staff and students) who does nothing — no click, typing, scrolling or
  touch — is signed out after 65 seconds; the last 5 seconds show a countdown with "Stay signed in". Signing in
  again goes back to the same page, and unsaved typing is put back. The attendance board, live test monitor,
  📖 Teach and a student writing a live test stay signed in while open. Admin: 🎚 Features -> "Sign out
  automatically after … seconds" (0 = never). The server also asks to sign in again after the browser was closed.

==== v5.0 ====
* The lecturer's signature is FORCED onto his existing results — also those already sent to the HOD: when the HOD,
  Examiner or Admin opens, prints or exports one again, the lecturer's signature is there (the signature kept when
  it was sent stays; an empty one is replaced by his real signature). A result brought in from the desktop app under
  a second account with the same name uses the signature of that name.
* A staff member who has results but no signature is taken to "✍ Add your signature" every time he signs in (sign
  on the screen or upload a picture), sees the signature box on top of each of his results, and is told once (🔔). Received results marks
  "✖ No lecturer signature yet — lecturer asked" until he signs.

==== v5.1 ====
* Signatures that were saved but did not show (a small signature on a big photo of a page printed as an invisible
  speck; a transparent picture; light pen): every signature is cleaned so it shows clearly — the empty paper around
  it is cut away and the ink is made dark. Done once for every signature already in the app (also the ones kept
  with sent results — the originals are kept in signatures/original/) and for every new one. A picture with no ink
  in it is refused ("sign again"), and an empty signature counts as no signature, so the lecturer is asked again.

==== v5.2 ====
* Replace signature = on every result at once: a new or replaced signature (My Account -> Replace signature, or the
  ✍ box) is put immediately on ALL the lecturer's results — drafts and the ones already sent to the HOD (their kept
  copies are replaced too). Opening, printing or exporting any of them shows the new signature straight away; the
  signature picture is never cached by the browser.

==== v5.3 ====
* Signatures: on screen, Print, PDF, Word and Excel the signature stands exactly on top of the date —
  "Lecturer's Sign/Date: 11/11/2026" with the lecturer's signature above 11/11/2026, and the HOD's above his date
  once he signs (until then his dots stay for signing by hand).
* PBT 0 (wrote the exam, scored zero): counted like everybody — Adjust marks and +TOTAL are added.
* PBT empty (did not write the exam): CA, TEST, CBT, PBT and Total are all empty (also when CA/TEST/CBT were typed),
  no adjustment is added, the grade shows ABS on screen, and the row is blank on Print/PDF/Word/Excel. The result can
  still be sent. Students added after an adjustment get it automatically (as before).
* The empty-PBT rule is applied ONCE to the results already in the app too — saved, sent and restored from the
  desktop app (e.g. a student with CA/TEST/CBT but no PBT who had a total now shows empty + ABS); the students'
  copies of those courses are taken off their dashboards.

==== v5.4 ====
* Every count on the dashboard opens its list: My sheets / Drafts / Sent to HOD / Replaced (older copies) open
  📂 Load Saved Work showing only those (a "Show only" choice is there to switch); the Department overview pills
  Draft / Sent to HOD / Replaced open 📥 Received results showing the courses still in draft, the results received,
  or the replaced older copies.
* Installer: a "Before you install — system requirements" page (Windows 10/11 64-bit, 4 GB RAM (8 GB recommended),
  disk space, network, firewall ports 5000/5443, browsers, keep the PC on).

==== VERSION NUMBER ====
* At the department's request the app is numbered VERSION 3.0 from here on (it contains everything listed above,
  up to and including the v5.4 notes). Installing it over any earlier copy keeps all records.

==== 3.0 (November update): SECURITY QUESTION FIX ====
* Answers are now checked loosely: capitals, spaces, full stops, commas, apostrophes, hyphens and Yoruba tone
  marks do not matter ("St. Mary's" = "st marys", "Àdùkẹ́" = "aduke"). Answers saved before still work.
* Choosing a different question in My Account now needs its answer too. Before, the old answer stayed with the
  new question, so the right answer to the new question was refused.
* The browser can no longer fill the answer box with an old answer: the box is always empty when the page opens.
* My Account warns when the question is still the one set at install (Easyplenty: "What is your name?",
  answer Aduke) so it can be changed to your own.

==== 3.0 (November update): 👆 FINGERPRINT / FACE SIGN-IN (staff and students) ====
* Sign in by touching the fingerprint sensor or looking at the camera: Windows Hello on PCs and laptops,
  fingerprint / face unlock on Android, Face ID / Touch ID on iPhone. The fingerprint and face never leave the
  device; the app keeps only a key for each registered device. The password always still works.
* Add a device once: staff in My Account, students on 🔑 Password ("👆 Add this device"). Then on the sign-in
  page press "👆 Sign in with fingerprint / face".
* Browsers allow this only on a secure address with a name (not http://192.168.x.x:5000). Admin page
  "👆 Fingerprint & face" sets one or both:
  A. Local address (free): e.g. https://<this PC name>.local:5443. The app makes its own certificate; each phone /
     PC installs it once from the page /trust (download + steps for Android, iPhone and Windows, with a QR code).
  B. Department domain: e.g. https://results.yourschool.edu.ng:5443. Point the name to this PC (DNS A record) and
     upload its certificate (fullchain.pem + privkey.pem, or one .pfx). Nothing to install on phones. The page
     shows when the certificate ends; upload the renewed one before then.
* A device registered on one address signs in on that address. The Admin sees every registered device and can
  remove one (lost or stolen phone), or turn the feature off.

==== 3.0 (November update): 🔄 ADDRESS FOLLOWS THIS PC'S NUMBER ====
* Admin, 👆 Fingerprint & face: tick "Follow this PC's number automatically". The secure address is then made
  from the PC's number, e.g. 172.23.20.26 gives https://172-23-20-26.sslip.io:5443. The free public service
  sslip.io turns the name back into the number, so every phone finds it (Android too). Phones need internet.
* When the number changes (another router or hotspot), the address changes by itself, the certificate covers the
  new name (nothing to install again), the sign-in page shows "The app's address changed", and after signing in
  with the password each person sees "Your fingerprint / face is not set for this address yet: Add this device".
  "Not now" hides it for 7 days on that device.
* Devices added on an old address are marked "old address"; the Admin can remove them all with one button.

==== 3.0 (November update): 🏛 DEPARTMENTS ====
* Admin, 🏛 Departments: create a department (full name, short name, institution, its own logo). Each department
  has its OWN database and folder (data folder\departments\<name>\): its own students, courses, curriculum,
  lecturers, HOD, Examiner, allocation, timetable, results, materials, tests, letterhead, logo, settings and
  backups. One department can never see or change another's. The first department (Civil Engineering) stays in
  the data folder as before; nothing of it moved.
* Everyone signs in on the same page: the app finds each person's own department by username or matric number.
  Usernames are unique in the whole app.
* "Make default": the department the sign-in page shows. "Close": its staff and students cannot sign in (nothing
  is deleted). Only an empty department can be deleted.
* The Admin moves between departments with the 🏛 box at the top.
* Service courses: on the Lecturers list (Course Allocation), the HOD adds "a lecturer from another department",
  then allocates his course(s). That lecturer opens this department from the 🏛 box and sees only his allocated
  courses there; his results go to THIS department's HOD. The HOD can remove that access.
* Fingerprint / face settings, the certificate, email settings and the department list are the same for the
  whole app.

==== 3.0 (November update): 📧 EMAIL ====
* No web hosting needed: the app sends through one email account (e.g. a Gmail with an App password) whenever
  this PC has internet. Without internet the emails wait and go out by themselves later.
* Admin, 📧 Email: the sending account, a test email, backups by email, and the list of emails (waiting / sent).
* Staff, My Account, 📧 My email: add the email and confirm it with the 6-digit code sent to it.
* On a result: "📧 Email me" (PDF, and Word / Excel if ticked). A PDF copy also goes each time a lecturer sends a
  result to the HOD (he can turn that off in My Account).
* Backups: once a day (after 5 pm, or the next time there is internet) the backup of every department is emailed
  to the Admin. A backup too big for one email goes as the database alone, or in numbered parts (join them with
  7-Zip).

==== 3.0 (November update): ✨ AI FOR QUESTIONS ====
* Lecturers can have objective (CBT) questions, theory questions and the full marking guide written by an online
  AI: Google Gemini (free allowance), Claude (Anthropic) or OpenAI (paid).
* Admin, ✨ AI for questions: paste the key(s) (Gemini: aistudio.google.com, Get API key), choose which service is
  used first, press Test (it finds the models the key can use and picks one). If the first service fails (no
  internet, the free limit used up), the next one with a key is tried. Every staff member may use it unless the
  Admin turns it off for him. The page also lists the last uses.
* From notes: Materials & assignments, open the material, 🖥 CBT / 📝 Theory exam questions, choose the pages,
  then "✨ Write them with ..." (with an optional note for the AI, e.g. "more calculations").
* ✨ Questions with AI (Exam Questions, "✨ Questions with AI"): choose the course, then write from
  📋 the curriculum topics week by week (untick any), ✍ topics you type, or 📄 the whole of one of your materials.
  - 📝 Theory: the AI writes THREE different sets (A, B, C), each following the exam rules in the app: the number
    of questions by the course units, the marks each, Question ONE compulsory, (a) (b) (c) parts with (i) (ii) (iii)
    sub-parts, with the full marking guide. Each set is shown exactly as it prints (heading, instruction, time,
    marks table). ⇄ Swap a question with the same question of another set (its marking guide moves with it);
    ↻ Write a set again. ✔ Use Set ... puts it in Exam Questions as the course's theory paper. Tick "Keep Set ...
    in the Question bank" for the sets you want to keep (the others are discarded); kept sets appear in the
    Question bank, where you can use one instead later or 🗑 delete it.
  - 🖥 Objective: ONE set of the CBT number of questions (CBT settings), 4 options A to D, one correct, with the
    answer key; written in batches of 40. Tick Remove on any you don't want, then put them in the CBT questions
    (add to or replace the ones there).
  - A paper already submitted or approved is never changed.
  - Four sources, which can be MIXED (tick more than one): 📋 curriculum topics, ✍ topics you type,
    📄 the whole of one of your materials, 📤 part of a material or a file you upload now. With notes and topics
    together, the AI follows the topics and uses the notes for the content, examples, numbers and wording.
  - 📤 Part of a material, or a file uploaded just for this (PDF, Word, PowerPoint, text, or a photo of a page): an
    uploaded file is not put in Materials or shown to students and is removed after a month. Untick the parts
    (headings) you do not want, or choose "Only pages … to …".
  - 📷 A scanned copy (pictures only, no text) is read by the AI first, 5 pages at a time, then the questions are
    written. The reading is kept, so the same file is not read again. This uses more of the free daily limit.
* The questions go into Exam Questions like the offline ones; marks always add up to the exam rules. Only the text
  of the notes / topics is sent, never anything about students. The lecturer checks everything before submitting.

==== 3.0 (November update): 📝 EXAM COLLATION + QUESTION BANK SEARCH ====
* Menu "📝 Exam collation" (right under Results collation); in Load Saved Work a closed folder "📁 📝 Exam
  collation" beside "📁 📥 Results collation": nothing of them shows in Load Saved Work until opened. On both pages
  a switch moves between them. HOD, Examiner and Admin only.
* Session (each year apart), semester, level: every allocated course with its 📝 theory paper + marking guide and
  its 🖥 CBT questions: lecturer, status (Sent / Approved / Returned / Draft / Not started), date and time sent,
  Late against the 📅 exam questions due date (set by the HOD / Admin), number of CBT questions.
* Each course: Review / Open, Questions PDF / Word / Excel, Guide PDF / Word / Excel, CBT PDF / Word (with the
  answer key) / Excel (the CBT file).
* 📦 Export at once: all levels or one; questions, marking guides, both, CBT or everything; PDF, Word, Excel or all
  three; a ZIP (folders by format and level) or one PDF; sent and approved, or approved only.
* ⏳ Not sent yet: each lecturer with the courses and what is missing (theory, CBT), ⏰ Remind one or all.
* 📋 Exam collation report in PDF / Word / Excel.
* 🔎 Search a course code, title or lecturer: every session's papers, CBT sets, old papers and kept AI sets of that
  course are listed with their exports: the question bank.

==== 3.0 (November update): ☕ THE SERVER PC KEEPS SERVING ====
* While the app runs, the PC that runs it does not go to sleep: the screen may turn off and the PC may be LOCKED,
  the other PCs and phones keep working. The server window says: "This PC will not sleep while the app is
  running". Closing the app gives normal sleep back.
* The first time, the app also sets Windows Power Options for when the PC is plugged in: sleep and hibernate
  Never, closing the lid Do nothing, network kept on in standby. On battery nothing is changed: keep the laptop
  plugged in while it serves the others.
* To leave Windows power settings alone, set the environment variable TOPS_ALLOW_SLEEP=1 before starting.
* Pressing the power button or choosing Start > Sleep still puts the PC to sleep (Windows does not let a program
  stop that).

==== 3.0 (November update): 📑 CURRICULUM UPLOAD CHECKED FIRST (PDF, WORD, EXCEL) ====
* Course Allocation → Curriculum, "📤 Upload the curriculum (PDF, Word or Excel)": the NBTE curriculum PDF, or the
  department's course structure in Word or Excel (tables with S/N, Course Code, Course Title, S, L, T, P, CU, CH,
  Prerequisite; the class and semester from the heading above each table, e.g. "ND I FIRST SEMESTER"). The heading
  is a help only: the class and semester of every table (and of every course) can be chosen on the next page.
* NOTHING IS SAVED ON UPLOAD. The next page shows every course in editable boxes, class by class, compared with the
  curriculum in the app: ➕ new · ✏ changed (in the app now → in the file) · = same · ➖ in the app but not in the
  file. Correct anything, move a course to another class / semester, ＋ add a course, then tick what to do:
  ✔ ticked = add (new) or replace (changed); Remove = take a course out. ✔ Apply my choices saves only the ticked
  ones; ✕ Cancel changes nothing. One curriculum per class: a course is replaced, never doubled.
* Taken note of: the status (C / E / G; GSE = G), L, T, P, CU, CH, prerequisite, the TOTAL row and the
  "C = .. E = .. G = .." line (⚠ when they do not add up), duplicate codes, prerequisites that are not courses,
  typing slips in codes ("1CT 102" → ICT 102), notes (e.g. "choose one elective…") and the summaries / graduation
  requirements (kept and shown under "📑 Course structure notes" on the Curriculum page).
* ➕ Add a local content course (Curriculum page): marked "Local content", allocated, timetabled and given results
  like any course; an upload never removes it unless you tick Remove.
* Course Allocation, step by step: every course has a "P practical" tick (the practical lecturer box appears when
  it is ticked); the change is kept in the curriculum. "✏ Amend this class's curriculum first" opens the class on
  the Curriculum page, with "← Back to Course Allocation".

==== 3.0 (November update): 📥 RESULTS COLLATION ====
* A folder of its own in Load Saved Work, "📥 Results collation (lecturers' results)" (also in the menu, in place
  of Received results). HOD, Examiner and Admin only.
* Session by session (each year apart), First / Second Semester, level by level (ND I … HND II): every allocated
  course with the result the lecturer SENT: who sent it, the date and time, number of students, late or not.
  Sent results go in at once (nothing to receive or approve); when a lecturer sends a course again, the new one
  replaces the earlier copy and the course shows "♻ sent again · earlier copy replaced".
* ⏳ Not sent yet: each lecturer with the courses expected from him (✏ = draft started), ⏰ Remind one or all.
* The HOD (and the Admin) write a 💬 comment on a result right there; the lecturer gets it as usual.
* Export: each course alone (PDF / Word / Excel), or at once (all levels or one level: one file with each course on
  its own page, a ZIP with one file per course, or all three formats together in one ZIP), and the 📋 collation
  report (sent with lecturer, date and time; not sent with names and courses) in PDF / Word / Excel.
* Due date and 🔓 Release to students are on the same page.

==== 3.0 (November update): 🗓 COURSE CURRICULUM (SERVICE COURSES) ====
* Menu "🗓 Course curriculum": the courses that are not in our uploaded NBTE curriculum, mostly the 🤝 service
  courses we teach to other departments (HOD / Admin see all of them; a lecturer sees his own courses). Also linked
  from each service course in Curriculum, from ✨ Questions with AI and from 📘 Lecture notes.
* 📎 Upload it (best): the other department's whole NBTE curriculum PDF (the app finds the course by its code and
  reads its week-by-week table itself), just the pages of the course (PDF or Word), or photos / a scan of the pages
  (several at once; the AI reads them, 5 pictures at a time).
* 🔎 Find the official curriculum online (needs the Google Gemini key): the AI searches the internet, opens the
  NBTE document and copies the course; when the PDF can be downloaded, the app reads it itself for an exact copy.
  The source link is shown: always check it.
* ✍ AI draft (last resort): an outline written by the AI, marked "AI draft, not the official NBTE curriculum".
* Whatever comes back is shown as a table to check and correct (week, Theory / Practical, General Objective,
  learning outcomes, activities). Nothing is used until you press ✔ Save and use it; then ✨ Questions with AI and
  📘 Lecture notes use it like any other course.

==== 3.0 (November update): 🎯 EXPORT BY SEVERAL GRADES ====
* Load Saved Work, "🎯 Choose grades and export…" opens a pop-up: tick one or more grades (A to F, ABS, No ATT),
  or use the quick ticks "Failed + ABS + No ATT" / "Passed (A to E)". Everyone with any of the ticked grades is
  exported in one file (PDF, Word or Excel) with the Grade column. Matric numbers and "Selected courses / All in
  list" work as before. ✕, Esc or a click outside closes it.

==== 3.0 (November update): ∑ TEXTBOOK MATHS ====
* Marking guides, question papers and the lecture notes now show calculations like a textbook: each step on its own
  centred line, real root signs, stacked fractions, powers and small letters below, ∑ and ⇒, the final answer in a
  box, and the marks of each step on the right. Same look on screen, in the PDF and in Word (real Word equations
  you can still edit); Excel gets plain text.
* Old marking guides change by themselves: typed working such as "sqrt(80^2 + (-60)^2) = 100 km/h (2 marks)",
  "V_C * 6 - 30 * 3 = 0 => V_C = 15 kN" or "theta = arctan(60/80) = 36.87 degrees" is drawn as maths, with the label
  ("Magnitude:") on its own line and the last result boxed. Sentences stay as they are.
* ✨ The AI now writes questions, marking guides and lecture notes in this format (LaTeX between $$ … $$; lecture
  notes: displayed steps and a boxed Answer).
* Typing your own: Exam Questions, "∑ Writing formulas" under the marking guide shows how (no codes needed).
* Needs the small package "ziamath": start.bat installs it by itself the first time (internet needed once).

==== 3.0 (November update): ⚡ FASTER START ====
* start.bat no longer opens the browser after a fixed 3 seconds (which showed "localhost refused to connect" while
  the app was still starting). The app now opens the browser itself the moment it is ready, in one tab only.
* The package check no longer loads every package in a separate Python first (that alone took many seconds on
  Windows): the app looks for missing packages without loading them, and installs them only when one is missing.
* The secure (https) door and the PC's network numbers are prepared beside the main server, never before it.

==== 3.0 (November update): 🤖 AI IN CLASS ====
* Menu "🤖 AI in class" (also "🤖 AI" in 📖 Teach, and on each material). Needs internet and an AI key (Admin,
  ✨ AI for questions). Staff only: students cannot chat with the AI.
* 💬 Ask AI: ask anything while teaching; "about the page I am teaching" sends that page's text too. Each answer:
  ⛶ Big screen (projector), 📺 On the board, 🎨 Draw this, Copy. The chat remembers today's questions of the course.
* 🎨 Draw it: describe the diagram ("cross-section of a superelevated road, label e and θ"); the AI draws a clean
  labelled drawing (free with Gemini). ✏ Change something and Redraw; ⛶ Big screen; ⬇ PNG / PDF; 📚 Keep in the
  course materials; 📺 Put on the class board. Realistic pictures appear only when the Admin adds a paid image
  service (Gemini with billing, or OpenAI).
* 📺 The board: the students of that course see the drawing / note in Live class on their phones (it refreshes by
  itself; items stay 4 hours). Drawings are cleaned: no scripts, links or outside files can run.

==== 3.0 (November update): 📘 LECTURE NOTES WITH AI ====
* Menu "📘 Lecture notes (AI)". Same on/off as all the AI (Admin, ✨ AI for questions: one switch per person).
* Choose one of your allocated courses: the app reads its week-by-week plan from the NBTE curriculum uploaded in
  Curriculum (Week, General Objective, Specific Learning Outcomes) and shows the topics in that order. Untick any
  you do not want now; choose the detail, worked examples, diagrams and exercises per topic.
* The AI writes the topics one after the other in the curriculum order (Week 1, Week 2 ...), saving each one as
  soon as it is written: explanation, definitions, proper formulas, worked examples step by step, labelled
  diagrams, summary, exercises and answers. You can leave the page; if the internet or the free daily limit stops
  it, press Continue later and it goes on from there.
* Each topic: ✔ I have checked it, 🔄 Rewrite (tell the AI what to change), 🎨 Redraw a diagram, ✏ Edit the text,
  move up / down, remove.
* ⬇ PDF: made by Microsoft Edge (or Chrome) on this PC, with cover, letterhead, contents, page numbers and the
  maths exactly as on screen (no internet needed). ⬇ Word: the formulas are real Word equations (editable).
* 📚 Publish to students: the PDF goes straight into the course's Materials (Publish again replaces it).
* Fixed: the curriculum's general objectives used for exam questions were read one page too far.

==== 3.0 (November update): FRESH RESULT ON A PHONE (FEW STUDENTS) ====
* "Type everything" with no students of the class in the Student Register now opens the typing table with empty
  rows (Matric No., Name, CA, TEST, CBT, PBT). Before, it opened the Results tab with no boxes to type in.
* ➕ Adjust marks for ALL students now reaches every student who wrote the exam, even when his CA / TEST / CBT box
  was left empty (the empty box counts as 0, so +5 CA gives him 5). A student with no PBT stays ABS and gets
  nothing. Applying the adjustment again, or saving the table, never adds it twice.
* An empty box stays empty after an adjustment; the grey number in it is the mark the student gets.
* "+ Add student" in the Results tab of a typed sheet adds a typed row (CA / TEST / CBT / PBT), not a PBT-only row.
* On a phone the results tables are narrower, the Matric No. stays in view while the row is swiped sideways, and a
  line above each table says to swipe for CA / TEST / CBT / PBT.

==== 3.0 (November update): TAB 2 FOR EVERY WAY, INSTANT VALUES, BACKUPS IN THREE PLACES ====
* Tab 2 percentages now work for every way of giving results except "My finished result" (kept exactly as
  uploaded). With "Type everything", a CA / TEST / CBT box left empty is worked out from the PBT with Tab 2;
  a mark you typed stays (Tab 2 max limits still hold it).
* As soon as a PBT is typed (Tab 1 or Tab 3), CA, TEST, CBT and the Total show at once, with the adjustment
  already in. Tab 1 "Type PBT only" has CA / TEST / CBT columns that fill as you type.
* "Apply to all" / "Reset to 0" first save what was just typed in the table, so a PBT typed a moment before is
  never lost. A new PBT typed after an adjustment gets the adjustment by itself (no need to apply again).
* Backups are kept in three places (Automatic backups page, Admin):
  1. this PC, as before (every 15 minutes and at sign-out);
  2. a second place on another disk: a flash drive, D: drive or a shared folder on another PC. Every automatic
     backup is copied there (the newest 20 kept). If the drive was not plugged in, it is copied when it is back;
  3. Gmail: one backup a day, at the first chance after the chosen hour (13:00 by default). Without internet it
     waits; a missed day goes at once; an older waiting backup is replaced by the newer one.
  The Backup pages show when each copy was last made and warn when one is more than 2 days old.

==== 3.0 (November update): STUDENTS ABSENT FROM THE EXAMINATION ====
* Load Saved Work has a box "🚫 Students absent from the examination" (no PBT, ABS): look in the Selected courses
  or All in the list (or an open folder), then choose "A file per course (ZIP)", "One file, a page per course" or
  "One list of all courses", in PDF, Word or Excel.
* Title: STUDENTS ABSENT FROM THE EXAMINATION. Each course has the note "The following students were absent from the
  examination of <course> (<level>, <semester> <session>). If you have a complaint, reach out to the lecturer,
  <lecturer>." (filled in by the app), then S/N, Matric No. and Name. A course with nobody absent is left out.
* Results collation (HOD, Examiner) has the same export for all the sent results of a semester, all levels or one.

==== 3.0 (November update): UPLOADING A FILE WITH ONLY THE PBT ====
* "Compute & show Results" sent you back to Tab 1 when the uploaded file had not been loaded yet (the column mapping
  waits for "Load students"). Now Compute loads the file by itself with the columns the app found, and goes to Tab 3.
  If the app cannot tell which column is the PBT, it opens the column mapping with a clear message.
* The PBT column is found even when it is called Score, Scores, Marks, Marks obtained, Result or Total (when there is
  no CA / TEST / CBT), or has no heading at all (the column that holds the scores).
* "Reg Number" and "Mat No" are read as the Matric No. column.
* The scores may be on any worksheet of the Excel file (not only the first).
* Old Excel files (.xls, Excel 97-2003) can be uploaded (package xlrd).
* Word (.docx) and PDF files with only the PBT work the same way (ruled tables and plain text lines). An old Word
  file (.doc) must first be saved as .docx; a scanned PDF (a picture) cannot be read.

==== 3.0 (November update): COURSE CURRICULUM STATUS, MISSING COURSES, WORD / EXCEL WEEK TABLES ====
* What the status means (shown on the Course curriculum page and in "Week-by-week plan of my courses" on every
  lecturer's dashboard, so each lecturer sees the status of his own courses):
  ✔ In the uploaded NBTE curriculum: the plan comes from the NBTE curriculum (sometimes "as CEC xxx", its NBTE
    code). Nothing to do.
  ✔ Saved: a plan was uploaded, found or drafted, checked and saved. Nothing to do.
  ⚠ Waiting to be checked: a plan was read or drafted but nobody confirmed it. Open it, correct it, ✔ Save.
  ✗ Missing: no weekly plan yet, so AI questions and lecture notes for that course are weaker. Open it and fix it.
* A Missing course can be fixed on its own page:
  1. "Same as ...?": the app shows the NBTE courses with a similar code or title. Press "Yes, link it", or choose
     one from the list, or press "Ask the AI" to let the AI find the matching NBTE course (you confirm it).
  2. Correct the title (anyone) or the code (HOD) when it was typed wrongly; the change is saved everywhere the
     course is used.
  3. Upload its curriculum: PDF, Word (.docx) or Excel (.xlsx / .xls). A table with a Week column is read
     straight (no AI). If some weeks are still empty, the AI fills ONLY those weeks, marked "✨ by AI".
  4. The course structure file (Code, Title, S, L, T, P, CU, CH, Prerequisite) gives the course details only
     (units, hours, prerequisite), not the weekly topics; the AI uses them when it drafts the weeks.
  Every change in the week table is saved by itself while you type.

==== 3.0 (November update): HOD BACKUP TO HIS OWN EMAIL ====
* Backup page (HOD): "Your department's backups in two places". 1. This PC (automatic, as before). 2. Your email:
  tick "Email the backup ... to me every day", type your Gmail (empty = the email confirmed in My account), choose
  the hour and Save. "Email me a backup now" sends one at once. Without internet it waits and goes out later.
* Email sending must be set up once in the app (📧 Email) for this to work.

==== 3.0 (November update): EVERYBODY CAN EMAIL HIS OWN BACKUP TO HIMSELF ====
* Backup page of every Lecturer, Examiner and Project Coordinator: "Your work in two places". Tick "Email my backup
  to me", type the Gmail (empty = the email confirmed in My account), choose the hour, Save. "Email me a backup now"
  sends one at once.
* Only that person's own work is in it (his result sheets, folders, Tab 2 settings and signature), nobody else's,
  even for an Examiner who can see other people's results. It restores with Backup & Restore, Restore backup.
* At most one a day, and only on a day the person's work changed. Without internet it waits; a newer one replaces
  an older one still waiting.
* The HOD's and the Admin's Backup pages list "Staff who email their own backup to themselves": who has it on, the
  address and when it last went.
* All of it goes through the one Gmail set up in 📧 Email (a free Gmail sends about 500 emails a day).

==== 3.0 (November update): READY AT SWITCH-ON, AN ADDRESS THAT DOES NOT CHANGE ====
* Installed app (tick "Start the app automatically" in the installer): a Windows start-up task starts the app as
  soon as the PC is switched on, BEFORE anybody signs in, and looks again every 5 minutes (it starts the app again
  if it ever stopped). The crest by the clock of whoever signs in talks to that server. "Stop the server" keeps it
  stopped until the PC is switched on again (or the app is opened).
* Never sleep: sleep and hibernate are set to Never, plugged in AND on battery, and closing the lid does nothing.
  Only the screen turns off.
* Admin, 🌐 Network & start-up: Server health (started when / by Windows, start-up task, sleep, name, port 80,
  hotspot), the addresses, the name of the app on the network, and this PC as the hotspot.
* Addresses that do not change:
  1. http://tops.local : the app announces its name on every network (iPhones, PCs, most Android 12+ phones).
     Port 80 is used when free, so no ":5000" is needed.
  2. This PC as the Windows Mobile hotspot: always http://192.168.137.1 . Tick "Switch this PC's hotspot on by
     itself", give a Wi-Fi name and password (8+). The app switches it on at start and every 2 minutes if it went
     off, and stops Windows turning it off when no phone is connected. Windows allows at most 8 devices, and the PC
     must be connected to something (Wi-Fi, cable or modem) to share a hotspot.
  3. /connect (sign-in page: "Open on another phone or PC", and the crest's "Address for other PCs / phones"):
     every current address with a QR code.
* Outside the app: BIOS "Restore on AC power loss: Power On" (switches on again after a power cut), and on a
  Wi-Fi router an address reservation for this PC.
* The new installer must be built (build.bat) and installed once on the main PC for the start-up task.

==== TOPS RESULT WEB PERSONAL v2.0 (one person, one PC) ====
* The same app, switched to the Personal edition by the file personal_edition.txt next to app.py (the 2.0
  zip and the 2.0 build kit have it; the department app 3.0 does not).
* Just one login: the Admin. Other accounts and students cannot sign in; the Staff/Student tabs, lecturer
  sign-up, fingerprint and "Open on another phone or PC" are gone from the sign-in page.
* This PC only: http://localhost:5050 (not on Wi-Fi, phones or hotspots). No start-up task, no firewall rule.
* "✔ Make it final" instead of "Send to HOD": the result is final at once and goes into Broadsheet & GPA,
  Detail Result Sheet, Reports and Success Failure Rate. No comments, no release to students.
* Hidden and closed: Staff accounts, Comments, Student complaints, Results / Exam collation, Materials &
  assignments, My classes, Live class, Project supervision / topics, Students, Student result check,
  Departments, Features, Fingerprint, Adverts, Network & start-up.
* The AI works as in 3.0 (AI for questions, Lecture notes, AI in class, Course curriculum).
* Its own data folder: C:\TOPS_Personal_Data (never mixed with C:\TOPS_Result_Data).
* Running from the source folder: double-click start.bat (personal_edition.txt must be beside app.py).

==== 3.0 / 2.0 (November update): RESET THE PASSWORD BY EMAIL ====
* Sign-in page, "Forgot password?": type the username OR the confirmed email address.
* If the account has a confirmed email (My account, 📧 My email) and the app's 📧 Email is set up, choose
  "📧 Email me a code": a 6-digit code goes to that email. Type it with the new password: the password is
  changed and you are signed in. "🔐 Answer my security question" still works beside it.
* The code works for 15 minutes and only once; 5 wrong codes cancel it; one new code a minute at most.
  The host PC needs internet to send it (without internet it waits and goes out later).

==== 3.0 / 2.0 (November update): SUCCESS FAILURE RATE FROM A SCANNED SHEET OR PHOTOS (OCR) ====
* Success Failure Rate, "From broadsheet(s) PDF": upload a SCANNED detail result sheet (a PDF of pictures, e.g. the
  Graduation Detail Result Sheet) or PHOTOS of its pages (JPG / PNG; all the pages of one sheet together). Typed
  PDFs are read as before.
* The pages are read on this PC with OCR (Tesseract), no internet and no AI. A progress bar shows the reading
  (about 3 to 5 minutes for a sheet of 5 pages). Photos are turned the right way, flattened and straightened first.
* The CHECK page shows everything read before it is used:
  - every score must agree with its grade (70 to 74 is AB ...); boxes it cannot be sure of are RED, with a picture
    of that box from the sheet under them: type the score;
  - AMBER boxes were put right from their grade (or a matric number from the class pattern): glance at them;
  - the session, semester, level, course codes, titles (from your Course curriculum when page 1 is faint),
    names, other courses and remarks can all be corrected; a row that is not a student can be left out.
  - "Show only the rows with red or amber boxes" makes it quick.
  It cannot be saved while a box has a grade but no score, a code is missing or two students share a matric No.
* Save: the sheet joins the uploaded broadsheets; the Success Failure Rate, the grade lists and the PDF / Word /
  Excel exports use it like a typed broadsheet. Uploading typed PDFs later keeps the sheets read with OCR.
* Tested on Document 39 (Graduation Detail Result Sheet, HND II 2025/2026, 5 pages, 75 students): page 2 was
  checked box by box against the sheet and all 262 boxes it was sure of were right; about 1 box in 8 was left red
  or amber. On a test phone photo of the same page, 1 of 259 sure boxes was wrong (a 5 read as 8), so a quick look
  at the scores is still wise for photos.
* The installer includes Tesseract. Running from the source folder: install Tesseract once
  (https://github.com/UB-Mannheim/tesseract/wiki, the 64 bit installer) and the packages in requirements.txt.

==== 3.0 / 2.0 (December update): FASTER, PRACTICAL COVERAGE, SEND TO WHATSAPP ====
SPEED
* Curriculum upload: a 170 to 230 page NBTE PDF is read in under a second (it took 8 to 20 seconds). All pages
  are read with a quick reader; only the course table pages are read in the careful layout way. Checking and
  saving reuse the same reading.
* The style sheet and scripts are sent compressed (about 6 times smaller) and kept by the browser; the logo is
  kept too. The TOPS crest is 87 KB instead of 418 KB, so every PDF and Word file is about 3 times smaller.
* New database indexes for the result lists. The PC's network address is looked up at most every 20 seconds.
* Network & start-up page, "Speed": any page that took more than 2 seconds is listed there with the time, so a
  slow part can be found and made faster.

PRACTICAL COVERAGE (menu: Practical coverage)
* The number of practicals of each course: the department's figure ("Numbers of practicals": type it, or read it
  from your Word or Excel Practical Coverage form), else counted from the NBTE "Practical Content" pages (each week
  entry, Revision left out). The HND figures of the department's form are built in.
* What to cover: each practical (weeks and what is done), from the NBTE pages or typed by the department, and
  the practical pages of the curriculum as a PDF.
* Each semester every lecturer with a practical course sees it on his Dashboard, gets a bell note and an email,
  and enters the number of practicals carried out. The coverage (%) is worked out.
* HOD, Examiner and the person who looks after the app: the coverage page, "Tell the lecturers now", reminders
  (app, email, WhatsApp to the group or to each lecturer), and the coverage in the department's form (Word, PDF,
  Excel; one semester or both). The OVERALL SUCCESS RATE line stays blank as on the form.

SEND TO WHATSAPP (menu: WhatsApp)
* WhatsApp does not allow an app to post in a group by itself, so the app prepares the message, your comment
  (signed with your name and role) and the file, then opens WhatsApp ready to send. On a phone the share screen
  opens with the file attached; on the PC WhatsApp opens with the message typed and the file is saved to drop in.
* Messages: result preparation started, who has not sent results, results received (with the Broadsheets),
  results released (class group), Success Failure Rate, course allocation, time table, project supervision,
  practicals (what each course covers, who has not entered, the coverage form), exam questions owed, course
  outline, assignment, test notice and test summary (class group), meeting notice or minutes with any file,
  backup report, any message.
* Reminders to each person open that person's chat directly when his WhatsApp number is saved (each person on his
  Dashboard, or the HOD on "WhatsApp numbers").
* Requests: "Please send your course outlines" goes to everyone in the app and to the WhatsApp group with a link.
  Each person answers in the app (text and file); you see who has answered and remind the rest.
* Your groups list (with the invite link if you want an "Open the group" button) and the last messages sent.
* Personal edition 2.0: WhatsApp sending is there; requests and reminders to other people are not.

THREE EXPORTS RULE
* Every export comes as PDF, Word and Excel. New: the Broadsheet and the scores of a live test now also come as
  PDF and Word, and an AI drawing as Word (Excel cannot hold a drawing). Course outlines stay PDF (they are the
  NBTE pages themselves) and the CBT stays Excel (the CBT file format).
* WhatsApp follows the same rule: allocation, time table, project supervision, Success Failure Rate, Broadsheets,
  results collation, exam questions collation, practical coverage and test scores go as PDF, Word and Excel.

==== 3.0 (December update 2): MY OWN AI KEY, PHONE APP THAT WORKS OFFLINE, ANDROID APP ====
MY OWN AI KEY (My account)
* Every staff member may add his own AI key (a free Google Gemini key from aistudio.google.com is enough) and
  press Save and test. The AI uses his own key first, so nobody shares the department's daily limit.
* "AI keys of the staff" (HOD, Examiner): who has a working key (the keys are never shown), and the switch
  "Department key as backup" for staff without a key or whose daily limit is finished.

PHONE APP (menu: Phone app)
* Open http://<this PC>/m on a phone (or install the Android app, see the Android build kit) and sign in once;
  choose a 4 digit PIN.
* Offline on the phone: prepare results (type CA, TEST, CBT, PBT, or only the exam score; totals and grades are
  worked out with the same rules as here), enter practicals carried out, answer requests (with a file), read the
  allocation, time table and notices, and use the AI with your own key (mobile data is enough).
* Everything waits in the phone's Outbox and is sent to this PC by itself when the phone is on the department
  WiFi or this PC's hotspot. A result sent from the phone arrives exactly as if it was sent from the PC (signature
  from the account, complete result rule, replaces an earlier one). If the same course was sent from elsewhere,
  the phone asks which copy to keep.
* On this PC, Phone app shows the addresses with QR codes, your phones (sign a lost phone out) and the drafts
  sent from the phone (AI questions, marking guides, lecture notes) as PDF, Word and Excel.
* Chrome can install it as an app ("Install app"); for working offline in Chrome use the secure address of the
  app. The Android app (APK) works offline on any address.

==== 3.0 (December update 3): THE PHONE APP DOES MORE WITHOUT THE PC ====
NEW RESULT SHEETS AND SAVED WORK ON THE PHONE
* New result sheet on the phone: class list from the Student Register, course title from the curriculum.
* Fill from a file on the phone (Excel, CSV or Word).
* My saved work: every result sheet of yours is kept on the phone, to open and correct offline.

EXAM QUESTIONS ON THE PHONE (Exam questions)
* For each of your courses: theory questions with the marking guide, and the objective (CBT) questions with the
  answer ticked. Type them, paste them or let the AI write them (your own key works with mobile data).
* Marking guide: start each answer with its number, 1(a). ... (b)(i) ... 2. ... and this PC puts every answer
  under its question.
* Keep on phone, Draft to PC or Send to HOD. A paper sent to the HOD / Examiner is locked, exactly as here; the
  HOD, Examiner and the person who looks after the app get a notice.

LECTURE NOTES ON THE PHONE (Notes and AI drafts)
* Type a lecture note or keep an AI draft and send it to the PC: it goes into Lecture notes here, one part for each
  "# Topic" line, ready to check, add diagrams, print and publish to the students.

REPORTS TO READ WITHOUT THE PC (only for those allowed to see them here)
* Broadsheet and GPA (as allowed by the permissions), Success Failure Rate, Results collation and Exam collation
  (HOD, Examiner, Admin). A copy from the last time the phone was updated, with its date.

PDF, WORD AND EXCEL MADE ON THE PHONE
* The reports, your score sheets, exam questions and notes are made on the phone in all three formats, to save
  or share (WhatsApp, email, Drive) with no connection. When connected, "Open it on the PC" gives this PC's copy
  with the logo.

==== 3.0 (December update 4): ALWAYS SIGN IN FIRST, FINGERPRINT, MY ACCOUNT ON THE PHONE ====
* The phone app always opens on the sign in, and asks again after a minute away. The first time: username and
  password (the PC address is found by itself on the department WiFi, or typed under "PC address").
* After that it opens with the fingerprint (Android app), the 4 digit PIN or the password, even with no
  connection. Fingerprint on or off: Settings. Five wrong tries clear the app on that phone.
* My account on the phone, the same as on the PC: my signature (signed with the finger, or a picture), change
  my password, security question (both checked by the PC), my name, my WhatsApp number, my own AI key; email is
  confirmed on the PC. Changes made with no connection wait in the Outbox.
* The sign first rule applies on the phone too: a result cannot be sent before the signature is saved; the
  phone opens My signature and then goes back to the result. The signature is on the score sheet made on the
  phone (PDF and Word).
* The phone app also starts with no PC at all: on the sign in, "Start with a 4 digit PIN" (no username or password;
  just the session and semester), then the PIN. Results, exam questions, notes and the signature are made and kept
  on the phone; when the phone later reaches the department PC, "Connect to the PC and send" signs in once and
  the whole Outbox is sent.
* "Everything the PC can do" on the phone now works offline: new result sheet, saved work, exam questions,
  lecture notes and AI in class (with your own AI key and mobile data), Broadsheet and GPA worked out on the phone
  from its result sheets, and the course curriculum (the week by week topics are kept on the phone after an
  update). The full app of the PC itself still needs the department WiFi.
* New result sheet on the phone has the same three tabs as the PC, with no connection: 1 Import Data (Raw PBT
  scores, My finished result, Type PBT only, Type everything; Excel, Word, PDF or CSV; the course information is
  read from the file's heading; My allocated courses), 2 Formula and Percentages (percentages, Total maximum, max
  limits, practical, attendance), 3 Results Table (Students, Passed, Failed, Pass rate; Adjust marks for ALL
  students; typed CA, TEST, CBT over the formula; RERUN; add or remove students; PDF, Word, Excel and Matric +
  Total; the original file; delete). Load Saved Work: search, folder and session, Results uploaded by lecturer,
  select several, delete, A- / A+, All my results. The settings and the original file go to the PC with the result.
* HOD, Examiner and Admin: the phone keeps a department copy (the results of the newest sessions, the course
  allocation, the curriculum, practical coverage), updated each time the phone reaches the PC. With no connection:
  Success Failure Rate from the results, or from broadsheet PDFs or photos read on the phone itself (OCR is in the
  Android app; check the numbers before sharing); Practical coverage (numbers of practicals, tell or remind the
  lecturers, the form in PDF, Word and Excel, upload the form for the PC); Course allocation (change a lecturer,
  practical, remove or allocate a course, publish); upload a curriculum PDF (the phone reads the course list at
  once, the PC reads everything when connected). All changes wait in the Outbox and are saved on the PC by
  themselves; a change the PC can no longer find (changed there meanwhile) is reported.

==== 3.0 (December update 5): THE PHONE AS THE PC ====
* The Android app carries the real TOPS Result Web. More, "This phone as the PC" (also on the sign in screen):
  Start as the PC, then turn on the phone's hotspot; other phones and laptops join it and open the address the
  phone shows (for example http://192.168.43.1:5000). Everything works as on the PC: results, approvals, release,
  collation, time table, register, live class and CBT tests for students, every export in PDF, Word and Excel.
* It keeps running with the screen off (a notification shows it). Keep the phone charging during a class.
* One department, one master: "Take the department from the PC" copies every database and file to the phone;
  "Send it back to the PC" returns everything done there. Both keep a safety copy first (auto_backups). Only the
  person who looks after the app can move the department.

==== 3.0 (December update 6): LOAD SAVED WORK AND TAB 3 ON THE PHONE, EVERY BUTTON OF THE PC ====
* Load Saved Work on the phone now has every command of the PC, always open (nothing hidden):
  Export (selected or all, separate files or one combined file), Matric & Total (selected, a folder, all),
  Export by grade / matric, Students absent from the examination (three layouts), Folders (New, Move here,
  Copy here, Rename, Remove, Export folder), Tools (Adjust Saved Marks, Edit Matric / Name, Student Register,
  Success Failure Rate), Collate lecturer results (many files or a whole folder) and, for the HOD, Examiner and
  the person who looks after the app, Approve all in a folder. Every export is PDF, Word and Excel.
* Tick results: a bar at the bottom gives Open in Tab 3, PDF, Word, Excel, All three, Matric & Total,
  Move to folder (or a new folder) and Delete. Tick all shown, and clear the ticks.
* Folders made on the phone are the same folders on the PC (they go through the Outbox).
* Tab 3 on the phone: Load Saved Work, Print view, PDF, Word, Excel, Send all three, Matric + Total in three
  formats, Email me (+Word, +Excel, sent by the PC), Original file and Delete sheet, all on show. Adjust marks
  for ALL students is always open. The Results Table is laid out like the PC table.
* Everything works with no connection; what needs the PC waits in the Outbox.

==== 3.0 (December update 7): THE PHONE COPIES THE WHOLE HEADING ====
* Tab 1 on the phone reads the heading of the file the same way the PC does: institution, department,
  programme / level, semester, full / part time, session, course code, course title and units are copied
  straight from the heading as written. Headings inside a table above the Matric No. row, and lines split
  with Enter inside one paragraph, are read too. Anything missing comes from the matric numbers, the course
  code, the file name, the curriculum or an earlier sheet of the same course. Collate uses the same reader.
* The Android app is now called TOPS CIVIL ENG APP. Powered by Engr. Isiaka Adigun.H, Easyplenty is at the
  bottom of every phone screen.

==== 3.0 (December update 8): WATERMARK ON EVERY PDF AND WORD FILE ====
* Every PDF and Word file the app makes, on the PC and on the phone, carries a faint diagonal watermark:
  CIVIL ENGINEERING DEPARTMENT. It is on every page and does not hide anything on the page.
* Settings (Admin only), Watermark: turn it on or off and change the text. Phones get the change at their
  next update. Excel files have no watermark.
* The Android app is now TOPS CIVIL ENG APP v2.1 (the file is TOPS_CIVIL_ENG_v2.1.apk).

==== 3.0 (December update 9): EVERY IMPORT ON THE PHONE CHECKED WITH REAL FILES ====
* Result sheet (Tab 1 and Collate): a table with two header rows and merged cells (CA | EXAM over
  CA | TEST | CBT | PBT) is read correctly; before, the PBT was looked for in the wrong column and the
  students came in empty. A file with only the PBT written is read as Raw PBT scores, so the formula
  works out CA, TEST and CBT. The PC and the phone copy the heading as written (title, department).
* Success Failure Rate from broadsheet PDFs: the phone now reads the TOPS detail result sheet the same way
  as the PC (one section per broadsheet, course titles from the legend). Checked with six real broadsheets:
  every course gives the same registered and passes as the PC. Levels written like "ND-PT 2" are read.
* Curriculum PDF: titles that go on to a second line are joined (checked with the ND and HND curricula).
* Practical coverage form (Word or Excel) is read on the phone with no connection; the PC gets the numbers.
* Curriculum screen on the phone: the course list can be exported (PDF, Word, Excel).
* All 66 exports of the phone (every screen) were opened and checked: PDF, Word and Excel, with the
  watermark on the PDF and Word files.

==== 3.0 (December update 10): OFFICIAL EXPORTS ON THE PHONE, PBT LOCKED, CANCEL SENDING ====
* Result exports from the phone (PDF, Word, Excel) now have the official TOPS layout of the PC: the logo with
  the heading (institution, DEPARTMENT, PROGRAMME/LEVEL, SCORE SHEET FOR COURSE CODE, COURSE TITLE), CA (CA,
  TEST) and Exam (CBT, PBT) under two header rows, Total (with the +TOTAL shown), RERUNNERS at the bottom, and
  Lecturer's and HOD's Sign/Date with the signatures (the same rules as the PC). The Excel copy has no pictures.
* Tab 3 on the phone: PBT is locked (🔒) when it came from your file, as on the PC.
* ↩ Cancel sending: a result or exam questions (theory or CBT) sent to the HOD can be taken back while the
  HOD (or the Examiner, or the person who looks after the app) has not opened it yet, on the PC and on the
  phone. Still in the phone's Outbox: taken out at once. Once the HOD has opened it, the lecturer is told to
  ask the HOD to return it. A cancelled result goes back to Draft, and the earlier result it replaced counts
  again.

==== 3.0 (December update 11): AI KEY ON THE PHONE APP ====
* 👤 My account, 🤖 My own AI key (also from Settings, 🤖 My AI key, and the 🔑 button on the AI screen):
  choose Google Gemini (free key), OpenAI or Claude, 🔗 Get a key opens the page where the key is made,
  paste it (👁 shows it), choose the model, then 💾 Save and test. The key is tested from the phone itself,
  kept on the phone and sent to your account on the PC. With it the AI works with mobile data or WiFi,
  without the PC. ⚡ Test my key and Remove are there too.
* The person who looks after the app also sees 🏢 Department AI key (for everyone): set or remove the
  department's key from the phone, and tick "Phones may use the department key without the PC" to let every
  staff phone use it away from the PC (untick to keep it on the PC only).
* AI key fix (build 20): the phone now asks the AI which models your key may use (Google retires models often,
  for example gemini-2.5-pro), tries them best first, and keeps the one that answers. A model retired later is
  replaced by itself the next time you use the AI. New Google keys that start with AQ. are accepted.
* AI faster with progress (build 21): with your own key the AI's writing now shows as it comes (the words appear
  live), with the number of words, the seconds and a progress bar, and ■ Stop. Gemini 3 models are asked for
  quick thinking, which answers much sooner. The same on the exam questions screen (✨ fill with AI).
