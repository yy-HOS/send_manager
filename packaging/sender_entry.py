import sys

from clinic_call import main
from device_config import main as configure_device


if __name__ == "__main__":
    if sys.argv[1:2] == ["configure-device"]:
        configure_device(sys.argv[2:])
    else:
        sys.exit(main(["sender", *sys.argv[1:]]))
