"""Course subset of sqlite3 backed by the same SQLite engine as the SQL workshop."""

from browser import self
import json


class Error(Exception):
    pass


class DatabaseError(Error):
    pass


class OperationalError(DatabaseError):
    pass


class IntegrityError(DatabaseError):
    pass


class ProgrammingError(DatabaseError):
    pass


def _call(action, **args):
    response = json.loads(self.workshopSQLite(json.dumps(dict(action=action, **args))))
    if "error" in response:
        message = response["error"]
        if "constraint failed" in message.lower():
            raise IntegrityError(message)
        if any(term in message for term in ("closed", "one statement", "binding")):
            raise ProgrammingError(message)
        raise OperationalError(message)
    return response["value"]


def _parameter(value):
    if isinstance(value, (bytes, bytearray)):
        return {"blob": list(value)}
    if value is not None and not isinstance(value, (str, int, float)):
        raise ProgrammingError("Unsupported SQLite parameter type")
    return value


class Connection:
    def __init__(self, database):
        self._id = _call("open", name=database)
        self.total_changes = 0

    def cursor(self):
        if self._id is None:
            raise ProgrammingError("Cannot operate on a closed database")
        return Cursor(self)

    def execute(self, sql, parameters=()):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters):
        return self.cursor().executemany(sql, parameters)

    def commit(self):
        _call("commit", id=self._id)

    def rollback(self):
        _call("rollback", id=self._id)

    def close(self):
        if self._id is not None:
            _call("close", id=self._id)
            self._id = None

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.commit()
        else:
            self.rollback()


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self._rows = iter(())
        self._closed = False
        self.description = None
        self.rowcount = -1
        self.lastrowid = None
        self.arraysize = 1

    def _check(self):
        if self._closed or self.connection._id is None:
            raise ProgrammingError("Cannot operate on a closed cursor or database")

    def execute(self, sql, parameters=()):
        self._check()
        if isinstance(parameters, dict):
            params = {key: _parameter(value) for key, value in parameters.items()}
        else:
            params = [_parameter(value) for value in parameters]
        result = _call("execute", id=self.connection._id, sql=sql, params=params)
        self._rows = (tuple(bytes(v["blob"]) if isinstance(v, dict) else v for v in row)
                      for row in result["rows"])
        self.description = tuple((name,) + (None,) * 6 for name in result["columns"]) or None
        self.rowcount = result["rowcount"]
        self.lastrowid = result["lastrowid"]
        self.connection.total_changes = result["total"]
        return self

    def executemany(self, sql, parameters):
        count = 0
        for params in parameters:
            self.execute(sql, params)
            count += self.rowcount
        self.rowcount = count
        return self

    def __iter__(self):
        self._check()
        return self

    def __next__(self):
        self._check()
        return next(self._rows)

    def fetchone(self):
        return next(self, None)

    def fetchall(self):
        return list(self)

    def fetchmany(self, size=None):
        rows = []
        for _ in range(self.arraysize if size is None else size):
            row = self.fetchone()
            if row is None:
                break
            rows.append(row)
        return rows

    def close(self):
        self._closed = True
        self._rows = iter(())


def connect(database):
    return Connection(database)
