"""A background tab can go hours without making an API request."""
from unittest.mock import patch

import dashboard as ui


def exercise(*, idle=None, disable=False):
    clock = 100
    visits = []
    with patch.object(ui.http.server, "ThreadingHTTPServer") as http, \
         patch.object(ui, "drain") as drain, \
         patch.object(ui.time, "monotonic", lambda: clock):
        server = http.return_value.__enter__.return_value
        server.server_port = 12345

        def request():
            nonlocal clock
            session = ui.load(ui.PORTFILE)
            assert session["port"] == server.server_port and session["key"] == server.key
            visits.append(session)
            if len(visits) == 1:
                clock += 3600
            elif len(visits) == 2:
                assert drain.call_count == 1
                server.last = clock  # Authenticated refresh in the same tab.
                clock += 3
            elif len(visits) == 3:
                assert drain.call_count == 2
                if disable:
                    ui.save(ui.D / "options.json", {"panel": False})
                else:
                    ui.stop()
            else:
                raise AssertionError("viewer did not stop")

        server.handle_request.side_effect = request
        ui.serve(no_browser=True, **({} if idle is None else {"idle": idle}))
        http.assert_called_once_with(("127.0.0.1", 0), ui.Handler)
        assert not ui.PORTFILE.exists() and not ui.STOPFILE.exists()
        assert visits == [visits[0]] * (3 if idle is None else 1)


exercise()
exercise(idle=5)
exercise(disable=True)
print("PASS viewer idle, refresh, explicit stop, test timeout and panel disable")
