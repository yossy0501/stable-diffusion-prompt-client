"""
main.py
SD Client エントリーポイント。
"""

from sd_client.app import App


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
