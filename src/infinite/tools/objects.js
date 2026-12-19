// JXA adapter for local Apple Events. Never activate applications or synthesize input.
function objects(appName, kind, query, target, verb, value) {
    const app = Application(appName)
    const rows = []
    const pad = n => ("0" + n).slice(-2)
    const date = d => d.getFullYear() + "-" + pad(d.getMonth()+1) + "-" + pad(d.getDate()) +
        "T" + pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds())
    function accept(row, item) {
        if (target && (row.id !== target.id || row.parent !== target.parent)) return
        if (verb) {
            if (Object.keys(row).some(k => row[k] !== target[k])) throw Error("Object changed")
            if (verb === "read") {
                const text = item.plaintext()
                if (item.passwordProtected() || item.id() !== row.id ||
                        item.container().id() !== row.parent ||
                        item.modificationDate().getTime() !== row.version)
                    throw Error("Note changed during read")
                return {text}
            }
            if (verb === "rename") item.name = value
            if (verb === "complete") item.completed = true
            if (verb === "move") {
                if (item.recurrence() || item.alldayEvent() || item.attendees().length)
                    throw Error("Only personal, timed, non-recurring events can move")
                const start = new Date(value + row.start.slice(10))
                if (date(start) !== value + row.start.slice(10)) throw Error("Invalid local time")
                const end = new Date(start.getTime() + row.duration)
                if (start > item.startDate()) item.endDate = end
                item.startDate = start
                item.endDate = end
            }
        }
        return row
    }
    if (kind === "events") {
        const day = new Date(query + "T00:00:00")
        const next = new Date(day)
        next.setDate(day.getDate()+1)
        for (const calendar of app.calendars()) {
            const parent = calendar.calendarIdentifier()
            if (target && target.parent !== parent) continue
            const events = calendar.events.whose(target ? {uid: target.id} :
                {_and: [{startDate: {_greaterThanEquals: day}}, {startDate: {_lessThan: next}}]})()
            if (verb && events.length !== 1) throw Error("Ambiguous event")
            for (const e of events) {
                const row = {id: e.uid(), parent, name: e.summary(), start: date(e.startDate()),
                             duration: e.endDate() - e.startDate(), version: e.sequence()}
                rows.push(accept(row,e))
                if (rows.length > 50) return rows
            }
        }
    } else {
        const items = app[kind]
        const matches = target ? items.whose({id: target.id})() :
            (query ? items.whose({name: {_contains: query}})() : items())
        if (verb && matches.length !== 1) throw Error("Ambiguous object")
        for (const item of matches) {
            if (kind === "notes" && item.passwordProtected()) continue
            const row = {id: item.id(), parent: item.container().id(), name: item.name(),
                         version: item.modificationDate().getTime()}
            if (kind === "reminders") row.completed = item.completed()
            rows.push(accept(row, item))
            if (rows.length > 50) break
        }
    }
    return rows.filter(Boolean)
}
