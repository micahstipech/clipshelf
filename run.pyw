"""Entry point. Any startup crash is written to a log and shown, since there's no console."""
import traceback


def _run():
    try:
        from clipshelf.app import main
        main()
    except Exception:
        err = traceback.format_exc()
        try:
            from clipshelf.config import data_dir
            (data_dir() / "crash.log").write_text(err, "utf-8")
        except Exception:
            pass
        try:
            import tkinter.messagebox as mb
            mb.showerror("Clip Shelf crashed", err[-1500:])
        except Exception:
            pass


_run()
