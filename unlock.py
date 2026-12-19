"""Unlocks a locked Linux desktop. The PC's own login system (PAM) checks the password, as its lock screen does."""
import ctypes
import getpass
import subprocess

HIDDEN_PROMPT, SUCCESS, CONV_ERR = 1, 0, 19  # PAM_PROMPT_ECHO_OFF, PAM_SUCCESS, PAM_CONV_ERR


class Message(ctypes.Structure):
    _fields_ = [("style", ctypes.c_int), ("text", ctypes.c_char_p)]


class Response(ctypes.Structure):
    _fields_ = [("text", ctypes.c_void_p), ("code", ctypes.c_int)]


TALK = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.POINTER(Message)),
                        ctypes.POINTER(ctypes.POINTER(Response)), ctypes.c_void_p)


class Conversation(ctypes.Structure):
    _fields_ = [("talk", TALK), ("data", ctypes.c_void_p)]


def right_password(password, service="login", folder=None):
    """Is this the password of the user who runs PhoneDesk? Blocks for about 3 seconds when it is wrong."""
    secret = password.encode()
    if not secret or b"\0" in secret:
        return False
    libc, pam = ctypes.CDLL(None), ctypes.CDLL("libpam.so.0")
    libc.calloc.restype = libc.strdup.restype = ctypes.c_void_p
    libc.calloc.argtypes = [ctypes.c_size_t, ctypes.c_size_t]
    libc.strdup.argtypes = [ctypes.c_char_p]

    @TALK
    def talk(count, messages, answers, _data):
        box = libc.calloc(count, ctypes.sizeof(Response))  # PAM frees it
        if not box:
            return CONV_ERR
        answers[0] = ctypes.cast(box, ctypes.POINTER(Response))
        for i in range(count):
            if messages[i].contents.style == HIDDEN_PROMPT:
                answers[0][i].text = libc.strdup(secret)
        return SUCCESS

    handle, conv, user = ctypes.c_void_p(), Conversation(talk, None), getpass.getuser().encode()
    if folder:  # only for the tests
        code = pam.pam_start_confdir(service.encode(), user, ctypes.byref(conv), str(folder).encode(),
                                     ctypes.byref(handle))
    else:
        code = pam.pam_start(service.encode(), user, ctypes.byref(conv), ctypes.byref(handle))
    if code != SUCCESS:
        raise OSError(f"PAM did not start (code {code})")
    code = pam.pam_authenticate(handle, 0)
    pam.pam_end(handle, code)
    return code == SUCCESS


def unlock():
    """Opens the lock screen of this user's desktop. Check the password first."""
    def run(*args):
        return subprocess.run(["loginctl", *args], capture_output=True, text=True, timeout=5, check=True).stdout.strip()

    run("unlock-session", run("show-user", getpass.getuser(), "--property=Display", "--value"))
