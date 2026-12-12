"""Execute one student program; the browser runs this module in a Worker."""

import builtins
import sys
import traceback
from virtual_files import VirtualFileSystem


class OutputStream:
    encoding = "utf-8"

    def __init__(self, write):
        self._write = write

    def write(self, text):
        self._write(str(text))
        return len(text)

    def flush(self):
        pass



def syntax_repair(line, detail):
    """Suggest one insertion only when that change parses as a complete statement."""
    # A bare word/phrase followed by a quote at the end of a print/input argument.
    # Ignore quotes in comments and leave expressions with operators ambiguous.
    prefix, paren, rest = line.partition("(")
    arg, close, trailer = rest.rpartition(")")
    callee = prefix.rsplit("=", 1)[-1].strip()
    text = arg.strip()
    simple_call = paren and close and callee in ("print", "input") and (
        not trailer.strip() or trailer.lstrip().startswith("#"))
    if (simple_call and len(text) > 1 and text[-1] in ("'", '"')
            and all(word.isalnum() or word.isidentifier() for word in text[:-1].split())
            and text[0].isalpha()):
        key, index, char = "MissingOpeningQuote", len(prefix) + 1 + len(arg) - len(arg.lstrip()), text[-1]
    elif (simple_call and text and text[0] in ("'", '"') and text[0] not in text[1:]
          and chr(92) not in text):
        key, index, char = "MissingClosingQuote", len(prefix) + 1 + len(arg), text[0]
    elif "'(' was never closed" in detail and "#" not in line:
        key, index, char = "UnclosedParenthesis", len(line.rstrip()), ")"
    else:
        return "", 0, ""
    suggestion = line[:index] + char + line[index:]
    try:
        compile(suggestion.lstrip(), "<suggestion>", "exec")
    except (SyntaxError, ValueError):
        return "", 0, ""
    return key, index + 1, suggestion


def execute(code, files, output, on_change, on_read=None, prompt=None, diagnostic=None):
    stream = OutputStream(output)
    old_stdout, old_stderr = sys.stdout, sys.stderr
    old_open, old_input, old_exit = builtins.open, builtins.input, sys.exit
    filesystem = VirtualFileSystem(files, on_change, on_read)
    error_line = None
    try:
        sys.stdout = sys.stderr = stream
        builtins.open = filesystem.open
        if prompt is not None:
            def input_text(message=""):
                value = prompt(str(message))
                if value is None:
                    raise EOFError("Saisie annulée")
                return str(value)
            builtins.input = input_text

        def exit_script(code=None):
            raise SystemExit(code)
        sys.exit = exit_script
        exec(compile(code, "<atelier>", "exec"), {"__name__": "__main__"})
    except SystemExit as exc:
        exit_code = getattr(exc, "code", exc.args[0] if exc.args else None)
        if exit_code is not None:
            output(str(exit_code) + "\n")
    except Exception as exc:
        frames = traceback.extract_tb(exc.__traceback__)
        student_frames = [frame for frame in frames if frame.filename == "<atelier>"]
        error_line = getattr(exc, "lineno", None)
        if student_frames:
            error_line = student_frames[-1].lineno
        header = "Erreur de syntaxe" if isinstance(exc, SyntaxError) else "Erreur"
        if error_line:
            header += f" :: à la ligne {error_line}"
        raw = header + "\n\n" + "".join(traceback.format_exception_only(type(exc), exc))
        if diagnostic:
            column = getattr(exc, "offset", None) or 1
            lines = code.splitlines()
            key, location, suggestion = "", 0, ""
            if isinstance(exc, SyntaxError) and error_line and 0 < error_line <= len(lines):
                key, location, suggestion = syntax_repair(lines[error_line - 1], str(exc))
            diagnostic(type(exc).__name__, str(exc), error_line or 0, location or column, key, suggestion, raw)
        else:
            output(raw)
    finally:
        filesystem.close_all()
        builtins.open, builtins.input, sys.exit = old_open, old_input, old_exit
        sys.stdout, sys.stderr = old_stdout, old_stderr
    return error_line
