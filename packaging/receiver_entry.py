import sys

from clinic_call import main


if __name__ == "__main__":
    sys.exit(main(["receiver", *sys.argv[1:]]))
