import socket, sys
for name in sys.argv[1:] or ["rooms", "scheduler", "rabbitmq", "notifier", "localhost"]:
    try:
        addrs = sorted({info[4][0] for info in socket.getaddrinfo(name, None, socket.AF_INET)})
        print(f"{name:<12} -> {', '.join(addrs)}")
    except socket.gaierror:
        print(f"{name:<12} -> (no such name)")