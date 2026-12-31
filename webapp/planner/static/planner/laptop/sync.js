// "Babylon Calendar", the app on your work Mac: tells Babylon what the meetings of one calendar are called. It is JavaScript
// for macOS (JXA), built and started by install.sh, and runs once each time it is started. It only reads the calendar, and
// sends each meeting's id, start, title and location: no descriptions, guests or links. What becomes of them is decided by
// Babylon (`services/laptop.py`). An error may never get out of `run`: macOS would show a dialog and wait for a click.

const VERSION = 1; // the same as in services/laptop.py
const DAYS_BACK = 1, DAYS_AHEAD = 15; // from the start of today
const DAY = 86400;
const FREE = 1, CANCELED = 3, DECLINED = 3; // EventKit's numbers
const FULL_ACCESS = 3;

// --- what is sent (no macOS in it, so it is tested in a browser)

function withoutLinks(text) {
  return text
    .replace(/\b(?:[a-z][a-z0-9+.-]*:\/\/|www\.)\S+/gi, " ") // https://meet.example/abc
    .replace(/(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?\/\S*/gi, " ") // meet.example/abc
    .replace(/\s+/g, " ")
    .replace(/(?:\s*[,;|])+(?=\s*[,;|])/g, "")
    .replace(/^[\s,;|<>()-]+|[\s,;|<>(-]+$/g, "");
}

function counts(event) {
  return event.availability !== FREE && event.status !== CANCELED && !event.declined && Boolean(event.id);
}

function reportOf(events) {
  const meetings = events.filter(counts).map((event) => ({
    id: event.id,
    start: event.start,
    title: event.title.trim(),
    location: withoutLinks(event.location),
  }));
  return { version: VERSION, events: meetings };
}

function inWords(answer, problem) {
  try {
    const said = JSON.parse(answer);
    return said.error || problem || `Babylon received ${said.received} meetings.`;
  } catch {
    return `Babylon gave an answer it doesn't understand: ${answer.slice(0, 200)}`;
  }
}

// --- the Mac

function text(value) {
  return ObjC.unwrap(value) || "";
}

function list(array) {
  return array.isNil() ? [] : ObjC.unwrap(array);
}

function wait(seconds) {
  $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(seconds));
}

function access() {
  return Number($.EKEventStore.authorizationStatusForEntityType(0));
}

function askForAccess() {
  let answered = access() === FULL_ACCESS;
  if (!answered) {
    $.EKEventStore.alloc.init.requestFullAccessToEventsWithCompletion(() => {
      answered = true;
    });
  }
  for (let i = 0; i < 600 && !answered && access() !== FULL_ACCESS; i++) wait(0.5);
  if (access() !== FULL_ACCESS) {
    throw new Error(
      "macOS doesn't let it read your calendars. Allow full access for Babylon Calendar in System Settings, Privacy & Security, Calendars.",
    );
  }
}

function eventsOf(name) {
  const store = $.EKEventStore.alloc.init;
  store.refreshSourcesIfNecessary;
  const found = list(store.calendarsForEntityType(0)).filter((calendar) => text(calendar.title) === name);
  if (found.length !== 1) {
    throw new Error(
      found.length ? `The Mac has ${found.length} calendars called ${name}.` : `The Mac has no calendar called ${name}. Add that account in System Settings, Internet Accounts.`,
    );
  }
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const at = (days) => $.NSDate.dateWithTimeIntervalSince1970(today.getTime() / 1000 + days * DAY);
  const during = store.predicateForEventsWithStartDateEndDateCalendars(at(-DAYS_BACK), at(DAYS_AHEAD), $([found[0]]));
  return list(store.eventsMatchingPredicate(during)).map((event) => ({
    id: text(event.calendarItemExternalIdentifier),
    start: Math.round(Number(event.startDate.timeIntervalSince1970)),
    title: text(event.title),
    location: text(event.location),
    availability: Number(event.availability),
    status: Number(event.status),
    declined: list(event.attendees).some((guest) => guest.isCurrentUser && Number(guest.participantStatus) === DECLINED),
  }));
}

function run() {
  ObjC.import("Foundation");
  ObjC.import("EventKit");
  // the app is in ~/Applications
  const app = text($.NSBundle.mainBundle.bundlePath);
  const files = `${app.split("/").slice(0, -2).join("/")}/Library/Application Support/Babylon Calendar/`;
  const quoted = (name) => `'${(files + name).replace(/'/g, "'\\''")}'`;
  const write = (name, content) =>
    $(content).writeToFileAtomicallyEncodingError(files + name, true, $.NSUTF8StringEncoding, null);
  let said;
  try {
    const mac = Application.currentApplication();
    mac.includeStandardAdditions = true;
    const name = text($.NSString.stringWithContentsOfFileEncodingError(files + "calendar", $.NSUTF8StringEncoding, null));
    let report;
    try {
      askForAccess();
      report = reportOf(eventsOf(name));
    } catch (error) {
      report = { version: VERSION, error: String(error.message || error) };
    }
    write("report.json", JSON.stringify(report)); // (nobody else can open the folder; curl takes it away)
    const answer = mac.doShellScript(
      `cd ${quoted("")}; /usr/bin/curl --config curl.conf --data-binary @report.json; done=$?; rm -f report.json; [ $done = 0 ]`,
    );
    said = inWords(answer, report.error);
  } catch (error) {
    said = `Babylon can't be reached: ${error.message || error}`;
  }
  write("last-run.txt", `${new Date().toString().slice(0, 24)}\n${said}\n`);
}
