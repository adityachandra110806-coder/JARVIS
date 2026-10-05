#!/usr/bin/env python3
"""
Council-authorized (HANDOVER.md SS177) experimental artifact for Package "Finding 1:
peer-to-polkit transport" of the JARVIS H0 controller-service G0 design.

Disposable research script using GLib/Gio (PyGObject bindings) over a private,
unnamed peer-to-peer D-Bus connection created from a local socketpair. Does NOT
contact the real system polkitd, does NOT touch any JARVIS state, and performs no
privileged operation -- this isolates exactly the disputed mechanism (how a file
descriptor survives real D-Bus message transport) from polkit's own daemon logic.

Claim under test (Council ruling SS176, finding 1):
  "polkit 124's polkit_subject_to_gvariant() emits the LOCAL descriptor number as the
   handle value; it does not remap that number into an attached list. The receiver
   interprets the handle as a LIST INDEX, obtains that descriptor and constructs the
   Subject with the supplied UID... local FD 17 appended to an empty list produces
   index 0; passing the serializer's unchanged handle 17 is wrong."

This experiment directly constructs a GVariant handle the CORRECT way (via
Gio.UnixFDList.append(), using the returned INDEX, not the raw fd number), transports
it across a real D-Bus message with a real attached GUnixFDList over a real peer-to-peer
GDBusConnection, and confirms the receiver recovers a working duplicate of the original
file descriptor using that index -- while also confirming that using the RAW LOCAL FD
NUMBER as the handle (the naive, wrong approach Council flagged) would silently retrieve
the WRONG descriptor (or fail) on the receiving side whenever the numbers differ.
"""
import os
import socket
import sys
import tempfile
import threading

import gi
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402


RESULT = {}


def run_receiver(conn_fd):
    """Receiver side: wraps its end of the socketpair as a peer-to-peer GDBusConnection
    (server-flags side), waits for one method call, and inspects the transported FD."""
    ctx = GLib.MainContext.new()
    ctx.push_thread_default()
    loop = GLib.MainLoop.new(ctx, False)

    sock = Gio.Socket.new_from_fd(conn_fd)
    conn = Gio.Socket.connection_factory_create_connection(sock)
    guid = Gio.dbus_generate_guid()

    dbus_conn = Gio.DBusConnection.new_sync(
        conn, guid,
        Gio.DBusConnectionFlags.AUTHENTICATION_SERVER | Gio.DBusConnectionFlags.AUTHENTICATION_ALLOW_ANONYMOUS,
        None, None,
    )

    def on_message(connection, message, incoming):
        if incoming and message.get_message_type() == Gio.DBusMessageType.METHOD_CALL:
            body = message.get_body()
            handle_index = body.get_child_value(0).get_handle()
            claimed_local_fd_number = body.get_child_value(1).get_int32()
            fd_list = message.get_unix_fd_list()
            RESULT["received_index"] = handle_index
            RESULT["claimed_local_fd_number"] = claimed_local_fd_number
            if fd_list is not None:
                try:
                    recovered_fd = fd_list.get(handle_index)
                    RESULT["recovered_fd_via_correct_index"] = recovered_fd
                    st = os.fstat(recovered_fd)
                    RESULT["recovered_fd_stat"] = (st.st_dev, st.st_ino)
                except GLib.Error as e:
                    RESULT["recovered_fd_error"] = str(e)
                # Also show what happens if a receiver naively treated the CLAIMED
                # local fd number as if it were directly usable / as an index:
                if claimed_local_fd_number != handle_index:
                    try:
                        wrong = fd_list.get(claimed_local_fd_number)
                        RESULT["wrong_lookup_using_raw_local_fd_number"] = wrong
                    except GLib.Error as e:
                        RESULT["wrong_lookup_using_raw_local_fd_number_error"] = str(e)
            loop.quit()
        return message

    dbus_conn.add_filter(on_message)
    loop.run()
    ctx.pop_thread_default()


def main():
    # A real, otherwise-meaningless file to transport the descriptor of -- stands in for
    # the SO_PEERPIDFD-obtained pidfd in the real design; the transport mechanism under
    # test does not care what kind of fd it is.
    tmp = tempfile.NamedTemporaryFile(prefix="pkg1_synthetic_fd_", delete=False)
    tmp.write(b"synthetic descriptor payload for Council SS177 package 1 experiment\n")
    tmp.flush()
    local_fd = tmp.fileno()
    local_fd_dup = os.dup(local_fd)  # a stable duplicate we control the lifetime of
    print(f"Sender's LOCAL file descriptor number for the synthetic pidfd stand-in: {local_fd_dup}")

    sender_sock, receiver_sock = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    receiver_sock.setblocking(True)
    sender_sock.setblocking(True)

    receiver_thread = threading.Thread(target=run_receiver, args=(receiver_sock.detach(),), daemon=True)
    receiver_thread.start()

    ctx = GLib.MainContext.new()
    ctx.push_thread_default()

    sock = Gio.Socket.new_from_fd(sender_sock.detach())
    conn = Gio.Socket.connection_factory_create_connection(sock)
    dbus_conn = Gio.DBusConnection.new_sync(
        conn, None, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT, None, None,
    )

    # THE CORRECT CONSTRUCTION (per Council ruling SS176's required completion):
    # append the local fd to a GUnixFDList and use the RETURNED INDEX as the GVariant
    # handle value -- never the raw local fd number.
    fd_list = Gio.UnixFDList.new()
    returned_index = fd_list.append(local_fd_dup)
    print(f"Gio.UnixFDList.append() returned index: {returned_index}  "
          f"(local fd number was {local_fd_dup} -- {'DIFFERENT' if returned_index != local_fd_dup else 'SAME'})")

    message = Gio.DBusMessage.new_method_call(
        None, "/org/example/Test", "org.example.Test", "Check",
    )
    body = GLib.Variant(
        "(hi)",
        (returned_index, local_fd_dup),  # (correct handle=index, plus the raw local fd number for comparison)
    )
    message.set_body(body)
    message.set_unix_fd_list(fd_list)

    dbus_conn.send_message(message, Gio.DBusSendMessageFlags.NONE)
    dbus_conn.flush_sync(None)

    receiver_thread.join(timeout=5)
    ctx.pop_thread_default()

    print()
    print("=== RESULTS ===")
    for k, v in RESULT.items():
        print(f"  {k}: {v}")

    assert "recovered_fd_via_correct_index" in RESULT, "receiver never recovered a descriptor via the correct index"
    orig_stat = os.fstat(local_fd_dup)
    assert RESULT["recovered_fd_stat"] == (orig_stat.st_dev, orig_stat.st_ino), (
        "recovered descriptor does not refer to the same underlying file as the original -- transport is broken"
    )
    print()
    print("PASS: using Gio.UnixFDList.append()'s RETURNED INDEX as the GVariant handle value,")
    print("      the receiver correctly recovers a working duplicate of the original descriptor")
    print("      (confirmed identical device/inode via fstat) across a REAL D-Bus message transport.")

    if RESULT.get("claimed_local_fd_number") != RESULT.get("received_index"):
        print()
        print("CONFIRMS Council's exact finding: the local fd number and the transported index are")
        print("DIFFERENT numbers. A receiver naively treating the local fd number as the index would")
        if "wrong_lookup_using_raw_local_fd_number" in RESULT:
            print(f"  incorrectly recover fd={RESULT['wrong_lookup_using_raw_local_fd_number']} "
                  f"(a different, likely-invalid slot) instead of the correct descriptor.")
        elif "wrong_lookup_using_raw_local_fd_number_error" in RESULT:
            print(f"  fail outright: {RESULT['wrong_lookup_using_raw_local_fd_number_error']}")
        print("      This is exactly the bug the design document's finding-1 correction had NOT specified")
        print("      how to avoid -- now settled: always use the index returned by GUnixFDList.append(),")
        print("      never the sender's own local fd number, as the GVariant handle value.")


if __name__ == "__main__":
    main()
