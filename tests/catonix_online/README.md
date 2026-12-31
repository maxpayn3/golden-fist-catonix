# The in-app online server's test (CATONIX)

A client written from kinnay's NintendoClients description (PRUDP v1, Kerberos, RMC) logs in to
`runtime/src/os/nex_server.cpp` through the authentication and secure servers, registers and checks the answers,
signatures and tickets. No network: the server is called directly.

```bash
R=$(git rev-parse --show-toplevel)
clang++ -std=c++20 -shared -fPIC -I$R/runtime/include -I$R/runtime/src bridge.cpp $R/runtime/src/os/nex_server.cpp \
    -lcrypto -o libnex.so
pip install pycryptodome
HOME=$(mktemp -d) python3 client.py           # ends with "ALL OK" (PRUDP minor version 3)
HOME=$(mktemp -d) MINOR=0 python3 client.py   # as Tekken Tag Tournament 2 talks: minor version 0, old-style signatures
```

With `MINOR=0` the client signs as the game does: CONNECT and its acknowledgement with no connection signature,
every later packet (both ways) with the server's SYN/ACK connection signature. The server picks the style from the
SYN's minor version (0 and 1: old). Build 7's server signed its CONNECT acknowledgement the new way, so the game
never took it and kept sending CONNECT ("Communicating..."); with `MINOR=0` that server fails here at the
CONNECT acknowledgement's signature.
