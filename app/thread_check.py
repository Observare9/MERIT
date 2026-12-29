def thread_check(rows, auto):
    # Check a discussion prefix in order. Pure Python, no imports or I/O.
    # Return None on any invalid input; never mutate the input.
    if type(auto) is not bool or type(rows) is not list or len(rows) > 12:
        return None
    for row in rows:
        if type(row) is not list or len(row) != 5:
            return None
        number, speaker, recipient, kind, parent = row
        if (type(number) is not int or type(speaker) is not str
                or type(recipient) is not str or type(kind) is not str
                or type(parent) is not int):
            return None

    stack = []  # (number, opener, recipient, kind)
    links = []  # (request_number, reply_number), in reply order
    closed = False
    delegated_c = False
    auto_due = False
    terminal = 'open'

    for index, row in enumerate(rows, 1):
        number, speaker, recipient, kind, parent = row
        if terminal != 'open' or number != index:
            return None
        if auto_due:
            # The automatic specialist result discharges nothing.
            if row != [2, 'C', 'peers', 'RESULT', 0]:
                return None
            auto_due = False
            continue

        if stack:
            top_number, opener, holder, top_kind = stack[-1]
        else:
            top_number, opener, holder, top_kind = 0, None, 'A', None
        if speaker != holder or parent != top_number:
            return None

        if kind in ('ASK', 'DELEGATE'):
            if speaker not in ('A', 'B'):
                return None
            if recipient == 'C':
                if kind != 'DELEGATE' or auto or delegated_c:
                    return None
                delegated_c = True
            elif recipient not in ('A', 'B') or recipient == speaker:
                return None
            stack.append((number, speaker, recipient, kind))
            auto_due = auto and index == 1 and kind == 'ASK'
        elif kind in ('ANSWER', 'RESULT'):
            request_kind = 'ASK' if kind == 'ANSWER' else 'DELEGATE'
            if top_kind != request_kind or recipient != opener:
                return None
            stack.pop()
            links.append((top_number, number))
            closed = True
        elif kind == 'FINAL':
            if speaker != 'A' or recipient != 'user' or stack or not closed:
                return None
            terminal = 'candidate'
        elif kind == 'PASS':
            if speaker not in ('A', 'B') or recipient != 'user':
                return None
            terminal = 'unresolved'
        else:
            return None

    return (terminal, tuple(item[0] for item in stack), tuple(links))
