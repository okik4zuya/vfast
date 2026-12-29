"""vfast Editor: edits one video or audio file on one timeline. Run: python gui/editor_main.py [file]"""
import os
import sys


def main():
    import customtkinter as ctk

    from editor.window import EditorWindow

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    window = EditorWindow()
    if len(sys.argv) > 1:
        window.open_video(os.path.abspath(sys.argv[1]))
    window.mainloop()


if __name__ == "__main__":
    main()
