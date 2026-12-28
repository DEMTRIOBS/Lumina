# core/processos.py
"""Processos auxiliares que nao sobrevivem ao Lumina.

O executavel e de arquivo unico: o processo que o Popen devolve e so o
carregador, e o programa de verdade roda num FILHO dele. `terminate()` matava
o carregador e o trabalho (OCR do livro inteiro) seguia sozinho ate o fim.
O "job" do Windows leva a arvore toda.
"""
import subprocess
import sys


def matar_junto(processo):
    """Amarra o processo a este: se o Lumina morrer (ate travado), o Windows
    encerra junto. Sem isto um tunel ou um OCR orfao seguiria rodando. Devolve a
    alca do "job" (tem de ficar viva) ou None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class _Basico(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                        ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD),
                        ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t),
                        ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t),
                        ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class _Contadores(ctypes.Structure):
            _fields_ = [(nome, ctypes.c_uint64) for nome in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class _Estendido(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", _Basico),
                        ("IoInfo", _Contadores),
                        ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int,
                                                ctypes.c_void_p, wintypes.DWORD]
        k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _Estendido()
        info.BasicLimitInformation.LimitFlags = 0x2000      # KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        if not k32.AssignProcessToJobObject(job, int(processo._handle)):
            return None
        return job
    except Exception:
        return None


def abrir(comando, **opcoes):
    """(processo, job). Nasce PAUSADO e so anda depois de amarrado: um filho
    criado antes disso ficaria de fora e sobreviveria ao `encerrar`."""
    if sys.platform != "win32":
        return subprocess.Popen(comando, **opcoes), None
    opcoes["creationflags"] = opcoes.get("creationflags", 0) | 0x4       # CREATE_SUSPENDED
    processo = subprocess.Popen(comando, **opcoes)
    try:
        job = matar_junto(processo)
    finally:
        import ctypes
        from ctypes import wintypes
        retomar = ctypes.WinDLL("ntdll").NtResumeProcess
        retomar.argtypes = [wintypes.HANDLE]
        retomar(int(processo._handle))
    return processo, job


def encerrar(processo, job=None):
    """Para o processo e tudo o que ele abriu."""
    if job:
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle(job)            # KILL_ON_JOB_CLOSE
        except Exception:
            pass
    try:
        if processo.poll() is None:
            processo.terminate()
    except Exception:
        pass


def rodar(comando, timeout, **opcoes) -> int:
    """`subprocess.run` que morre junto com o Lumina. Devolve o codigo."""
    processo, job = abrir(comando, **opcoes)
    try:
        return processo.wait(timeout=timeout)
    finally:
        encerrar(processo, job)
