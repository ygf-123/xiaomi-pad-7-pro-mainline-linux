#!/bin/sh
if timeout 1 python3 -c "import socket; s=socket.create_connection(('172.16.42.3',3128),0.8); s.close()" 2>/dev/null; then
    echo "http://172.16.42.3:3128"
else
    echo "DIRECT"
fi
