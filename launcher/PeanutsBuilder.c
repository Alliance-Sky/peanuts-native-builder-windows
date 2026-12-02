#define UNICODE
#define _UNICODE
#include <windows.h>
#include <wchar.h>

static void show_error(const wchar_t *msg) {
    MessageBoxW(NULL, msg, L"Peanuts Native Builder", MB_OK | MB_ICONERROR);
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR lpCmdLine, int nCmdShow) {
    (void)hInst;
    (void)hPrev;
    (void)nCmdShow;

    wchar_t exe_path[MAX_PATH * 4];
    DWORD n = GetModuleFileNameW(NULL, exe_path, (DWORD)(sizeof(exe_path) / sizeof(exe_path[0])));
    if (n == 0 || n >= sizeof(exe_path) / sizeof(exe_path[0])) {
        show_error(L"Could not locate PeanutsBuilder.exe directory.");
        return 1;
    }

    wchar_t *slash = wcsrchr(exe_path, L'\\');
    if (slash) {
        *slash = L'\0';
    }

    wchar_t py_path[MAX_PATH * 4];
    wchar_t gui_path[MAX_PATH * 4];
    swprintf(py_path, sizeof(py_path) / sizeof(py_path[0]), L"%ls\\env\\python.exe", exe_path);
    swprintf(gui_path, sizeof(gui_path) / sizeof(gui_path[0]), L"%ls\\gui\\peanuts_gui_win.py", exe_path);

    if (GetFileAttributesW(py_path) == INVALID_FILE_ATTRIBUTES) {
        show_error(L"Bundled Python runtime (env\\python.exe) is missing.\nRe-extract the full archive.");
        return 1;
    }
    if (GetFileAttributesW(gui_path) == INVALID_FILE_ATTRIBUTES) {
        show_error(L"GUI script (gui\\peanuts_gui_win.py) is missing.\nRe-extract the full archive.");
        return 1;
    }

    wchar_t cmd[MAX_PATH * 12];
    if (lpCmdLine && lpCmdLine[0] != L'\0') {
        swprintf(cmd, sizeof(cmd) / sizeof(cmd[0]), L"\"%ls\" \"%ls\" %ls", py_path, gui_path, lpCmdLine);
    } else {
        swprintf(cmd, sizeof(cmd) / sizeof(cmd[0]), L"\"%ls\" \"%ls\"", py_path, gui_path);
    }

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    ZeroMemory(&pi, sizeof(pi));
    si.cb = sizeof(si);
    // no console window comes from CREATE_NO_WINDOW; a hiding show state here would also hide the window's first show

    BOOL ok = CreateProcessW(
        py_path,
        cmd,
        NULL,
        NULL,
        FALSE,
        CREATE_NO_WINDOW,
        NULL,
        exe_path,
        &si,
        &pi
    );

    if (!ok) {
        show_error(L"Failed to launch Peanuts Native Builder.");
        return 1;
    }

    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
