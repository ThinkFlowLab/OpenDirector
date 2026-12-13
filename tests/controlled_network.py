"""Fail closed if an isolated provider fixture loses its mock HTTP transport."""
import ipaddress
import socket


def local_connections_only():
    connect=socket.socket.connect
    connect_ex=socket.socket.connect_ex
    def check(sock,address):
        if sock.family not in {socket.AF_INET,socket.AF_INET6}:return
        try:local=ipaddress.ip_address(address[0]).is_loopback
        except ValueError:local=address[0]=='localhost'
        if not local:raise AssertionError('Controlled generation fixture attempted a non-loopback socket; provider/download HTTP must use mock transport')
    def guarded_connect(sock,address):check(sock,address);return connect(sock,address)
    def guarded_connect_ex(sock,address):check(sock,address);return connect_ex(sock,address)
    socket.socket.connect=guarded_connect
    socket.socket.connect_ex=guarded_connect_ex
