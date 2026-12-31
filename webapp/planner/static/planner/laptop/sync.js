// "Babylon Calendar", the app on your work Mac: tells Babylon what the meetings of one calendar are called, and keeps the
// events of your Babylon projects in it. It is JavaScript for macOS (JXA), built and started by install.sh, and runs once
// each time it is started. Of each meeting it sends the id, start, title and location: no descriptions, guests or links. It
// changes only events it made itself. When Babylon asks, it presses View, Refresh Calendars in Apple Calendar. What becomes of them is decided by Babylon (`services/laptop.py`). An error may never
// get out of `run`: macOS would show a dialog and wait for a click.

const VERSION = 3; // the same as in services/laptop.py
const DAYS_BACK = 1, DAYS_AHEAD = 15; // from the start of today
const DAY = 86400;
const ROUNDS = 4; // how often it asks what to do in one run
const FREE = 1, CANCELED = 3, DECLINED = 3; // EventKit's numbers
const FULL_ACCESS = 3;

// --- what is sent and done (no macOS in it, so it is tested in a browser)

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

const isAt = (event, span) => event.start === span.start && event.end === span.end;

// The one event with this id that the app may change, or why there is none. It has to be one it made (`made`: their ids;
// after a new installation its name has to be the one Babylon gave it), and where Babylon thinks it is.
function own(calendar, made, wanted, places) {
  const found = calendar.find(wanted.uid);
  if (!found.length) return { said: "gone" };
  if (found.length > 1 || found[0].repeats) return { said: "repeats" };
  const [event] = found;
  if (!made.has(wanted.uid) && event.title !== wanted.was.title) return { said: "foreign" };
  const known = places.filter((place) => place.start !== undefined);
  if (wanted.was.start !== undefined && !known.some((place) => isAt(event, place))) return { said: "stale" };
  return { event };
}

function put(calendar, made, wanted) {
  if (!wanted.uid) {
    // made in a run that broke off before it could say so?
    const uid = calendar.twin(wanted.title, wanted) || calendar.create(wanted);
    if (!uid) return { said: "failed", why: "macOS gave the new event no id." };
    made.add(uid);
    return { said: "done", uid };
  }
  const { event, said } = own(calendar, made, wanted, [wanted.was, wanted]);
  if (!event) return { said };
  calendar.change(event, wanted);
  made.add(wanted.uid);
  return { said: "done" };
}

function remove(calendar, made, wanted) {
  const uid = wanted.uid || calendar.twin(wanted.was.title, wanted.was);
  if (!uid) return { said: "removed" };
  const { event, said } = own(calendar, made, { ...wanted, uid }, [wanted.was]);
  if (!event) return { said: said === "gone" ? "removed" : said };
  calendar.remove(event);
  made.delete(uid);
  return { said: "removed" };
}

function look(calendar, uid) {
  const [event] = calendar.find(uid);
  return event ? { uid, said: "there", start: event.start, end: event.end } : { uid, said: "gone" };
}

// Do what Babylon asks; one that fails doesn't stop the others. `keep(results, made)` is called after each one.
function carryOut(answer, calendar, made, keep) {
  const results = [];
  const attempt = (what, doing) => {
    let result;
    try {
      result = doing();
    } catch (error) {
      result = { said: "failed", why: String(error.message || error) };
    }
    results.push({ ...what, ...result });
    keep(results, made);
  };
  for (const uid of answer.ask || []) attempt({ uid }, () => look(calendar, uid));
  for (const wanted of answer.remove || []) {
    attempt({ part: wanted.part, uid: wanted.uid }, () => remove(calendar, made, wanted));
  }
  for (const wanted of answer.put || []) {
    attempt({ part: wanted.part, uid: wanted.uid }, () => put(calendar, made, wanted));
  }
  return results;
}

// Report, do what Babylon asks for, and say what came of it, until it asks for nothing more. `files.pending` are results
// that an earlier run couldn't deliver. Returns Babylon's first answer.
function converse(report, calendar, files, post) {
  const made = new Set(files.made());
  let results = files.pending(), first;
  for (let round = 0; round < ROUNDS; round++) {
    const answer = post(round ? { ...report, events: [], results } : { ...report, results });
    first = first || answer;
    const asked = JSON.parse(answer);
    if (asked.error) return round ? answer : first;
    files.keep([], made);
    if (!calendar || ![asked.put, asked.remove, asked.ask].some((list) => list && list.length)) break;
    results = carryOut(asked, calendar, made, files.keep);
  }
  return first;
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

const dateOf = (seconds) => $.NSDate.dateWithTimeIntervalSince1970(seconds);
const secondsOf = (date) => Math.round(Number(date.timeIntervalSince1970));

// The one calendar with this name, as the functions above use it.
function openCalendar(name) {
  const store = $.EKEventStore.alloc.init;
  store.refreshSourcesIfNecessary;
  const named = list(store.calendarsForEntityType(0)).filter((calendar) => text(calendar.title) === name);
  if (named.length !== 1) {
    throw new Error(
      named.length ? `The Mac has ${named.length} calendars called ${name}.` : `The Mac has no calendar called ${name}. Add that account in System Settings, Internet Accounts.`,
    );
  }
  const [calendar] = named;
  const id = text(calendar.calendarIdentifier);
  const between = (start, end) =>
    list(store.eventsMatchingPredicate(store.predicateForEventsWithStartDateEndDateCalendars(dateOf(start), dateOf(end), $([calendar]))));
  const seen = (event) => ({
    event,
    title: text(event.title),
    start: secondsOf(event.startDate),
    end: secondsOf(event.endDate),
    repeats: Boolean(event.hasRecurrenceRules),
  });
  const save = (event, wanted) => {
    event.title = wanted.title;
    event.notes = wanted.notes;
    event.startDate = dateOf(wanted.start);
    event.endDate = dateOf(wanted.end);
    if (!store.saveEventSpanCommitError(event, 0, true, null)) throw new Error("macOS refused to save the event.");
    return text(event.calendarItemExternalIdentifier);
  };
  return {
    events(start, end) {
      return between(start, end).map((event) => ({
        id: text(event.calendarItemExternalIdentifier),
        start: secondsOf(event.startDate),
        title: text(event.title),
        location: text(event.location),
        availability: Number(event.availability),
        status: Number(event.status),
        declined: list(event.attendees).some((guest) => guest.isCurrentUser && Number(guest.participantStatus) === DECLINED),
      }));
    },
    synced() {
      try {
        const date = calendar.source.valueForKey("lastSyncEndDate"); // (not documented, so it may go)
        return date.isNil() ? null : secondsOf(date);
      } catch {
        return null;
      }
    },
    find: (uid) =>
      list(store.calendarItemsWithExternalIdentifier(uid))
        .filter((item) => item.isKindOfClass($.EKEvent) && text(item.calendar.calendarIdentifier) === id)
        .map(seen),
    twin(title, span) {
      const same = between(span.start, span.end).map(seen).find((event) => event.title === title && isAt(event, span));
      return same ? text(same.event.calendarItemExternalIdentifier) : "";
    },
    create(wanted) {
      const event = $.EKEvent.eventWithEventStore(store);
      event.calendar = calendar;
      event.availability = 0; // busy
      return save(event, wanted);
    },
    change: ({ event }, wanted) => void save(event, wanted),
    remove({ event }) {
      if (!store.removeEventSpanCommitError(event, 0, true, null)) throw new Error("macOS refused to delete the event.");
    },
  };
}

const NOT_ALLOWED =
  "macOS doesn't let it press Refresh Calendars. Allow Babylon Calendar in System Settings, Privacy & Security, Accessibility.";

const mayPress = () => Boolean($.AXIsProcessTrusted());

// Have macOS ask you for what `refresh` needs
function askToPress() {
  $.AXIsProcessTrustedWithOptions($({ AXTrustedCheckOptionPrompt: true }));
  Application("System Events").processes.length;
}

// Apple Calendar gets changes from Google when it is opened, and when its menu item is pressed; it stays hidden
function refresh(mac) {
  if (!$.NSRunningApplication.runningApplicationsWithBundleIdentifier("com.apple.iCal").count) {
    mac.doShellScript("/usr/bin/open -gj -b com.apple.iCal");
    return;
  }
  const menus = Application("System Events").processes.byName("Calendar").menuBars[0].menuBarItems;
  menus.byName("View").menus[0].menuItems.byName("Refresh Calendars").click();
}

function run() {
  ObjC.import("Foundation");
  ObjC.import("EventKit");
  ObjC.import("AppKit");
  ObjC.import("ApplicationServices");
  // the app is in ~/Applications
  const app = text($.NSBundle.mainBundle.bundlePath);
  const files = `${app.split("/").slice(0, -2).join("/")}/Library/Application Support/Babylon Calendar/`;
  const quoted = (name) => `'${(files + name).replace(/'/g, "'\\''")}'`;
  const write = (name, content) =>
    $(content).writeToFileAtomicallyEncodingError(files + name, true, $.NSUTF8StringEncoding, null);
  const read = (name) => text($.NSString.stringWithContentsOfFileEncodingError(files + name, $.NSUTF8StringEncoding, null));
  const stored = (name) => {
    try {
      return JSON.parse(read(name) || "[]");
    } catch {
      return [];
    }
  };
  const notes = {
    made: () => stored("made.json"),
    pending: () => stored("results.json"),
    keep(results, made) {
      write("made.json", JSON.stringify([...made]));
      write("results.json", JSON.stringify(results));
    },
  };
  const mac = Application.currentApplication();
  mac.includeStandardAdditions = true;
  let said, asked = {};
  try {
    const post = (report) => {
      write("report.json", JSON.stringify(report)); // (nobody else can open the folder; curl takes it away)
      return mac.doShellScript(
        `cd ${quoted("")}; /usr/bin/curl --config curl.conf --data-binary @report.json; done=$?; rm -f report.json; [ $done = 0 ]`,
      );
    };
    let report, calendar;
    try {
      askForAccess();
      calendar = openCalendar(read("calendar"));
      const today = new Date();
      today.setHours(0, 0, 0, 0);
      const midnight = today.getTime() / 1000;
      report = { ...reportOf(calendar.events(midnight - DAYS_BACK * DAY, midnight + DAYS_AHEAD * DAY)), synced: calendar.synced() };
    } catch (error) {
      calendar = null;
      report = { version: VERSION, error: String(error.message || error) };
    }
    report.refresh = mayPress() ? read("refresh.txt") : NOT_ALLOWED;
    const answer = converse(report, calendar, notes, post);
    said = inWords(answer, report.error);
    asked = JSON.parse(answer);
  } catch (error) {
    said = `Babylon can't be reached: ${error.message || error}`;
  }
  write("last-run.txt", `${new Date().toString().slice(0, 24)}\n${said}\n`);

  // last, as macOS may ask you something first and wait for the answer
  let problem;
  try {
    if (read("ask-to-press")) {
      $.NSFileManager.defaultManager.removeItemAtPathError(files + "ask-to-press", null);
      askToPress();
    }
    if (!asked.refresh || !mayPress()) return;
    refresh(mac);
    problem = "";
  } catch (error) {
    problem = `Apple Calendar can't be refreshed: ${error.message || error}`;
  }
  write("refresh.txt", problem);
}
