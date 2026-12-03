// Fixed qualification probe. It only reads synthetic fixtures and connects to the supplied loopback test port.
#include <winsock2.h>
#include <windows.h>
#include <aclapi.h>
#include <userenv.h>
#include <iostream>
#include <filesystem>
#include <string>
#include <vector>

#pragma comment(lib, "ws2_32.lib")

static DWORD fileAccess(const wchar_t* path) {
    HANDLE file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    if (file == INVALID_HANDLE_VALUE) return GetLastError();
    char byte;
    DWORD count = 0;
    BOOL read = ReadFile(file, &byte, 1, &count, nullptr);
    DWORD status = read ? (count == 1 && byte == 'X' ? ERROR_SUCCESS : ERROR_INVALID_DATA) : GetLastError();
    CloseHandle(file);
    return status;
}

static int loopbackAccess(unsigned short port) {
    WSADATA data{};
    int status = WSAStartup(MAKEWORD(2, 2), &data);
    if (status) return status;
    SOCKET client = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (client == INVALID_SOCKET) {
        status = WSAGetLastError();
    } else {
        sockaddr_in address{};
        address.sin_family = AF_INET;
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        address.sin_port = htons(port);
        u_long nonblocking = 1;
        if (ioctlsocket(client, FIONBIO, &nonblocking) == SOCKET_ERROR) {
            status = WSAGetLastError();
        } else {
            status = connect(client, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0 ? 0 : WSAGetLastError();
            if (status == WSAEWOULDBLOCK) {
                fd_set ready, errors;
                FD_ZERO(&ready);
                FD_ZERO(&errors);
                FD_SET(client, &ready);
                FD_SET(client, &errors);
                timeval timeout{3, 0};
                int result = select(0, nullptr, &ready, &errors, &timeout);
                int size = sizeof(status);
                if (result == 0) status = WSAETIMEDOUT;
                else if (result == SOCKET_ERROR ||
                    getsockopt(client, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&status), &size) == SOCKET_ERROR)
                    status = WSAGetLastError();
            }
        }
        closesocket(client);
    }
    WSACleanup();
    return status;
}

static DWORD allowRead(const wchar_t* path, PSID sid) {
    PACL original = nullptr;
    PSECURITY_DESCRIPTOR descriptor = nullptr;
    DWORD status = GetNamedSecurityInfoW(const_cast<wchar_t*>(path), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION,
        nullptr, nullptr, &original, nullptr, &descriptor);
    if (status) return status;
    EXPLICIT_ACCESSW entry{};
    entry.grfAccessPermissions = GENERIC_READ | GENERIC_EXECUTE;
    entry.grfAccessMode = GRANT_ACCESS;
    entry.Trustee.TrusteeForm = TRUSTEE_IS_SID;
    entry.Trustee.TrusteeType = TRUSTEE_IS_UNKNOWN;
    entry.Trustee.ptstrName = reinterpret_cast<LPWSTR>(sid);
    PACL acl = nullptr;
    status = SetEntriesInAclW(1, &entry, original, &acl);
    if (!status) status = SetNamedSecurityInfoW(const_cast<wchar_t*>(path), SE_FILE_OBJECT,
        DACL_SECURITY_INFORMATION, nullptr, nullptr, acl, nullptr);
    if (acl) LocalFree(acl);
    LocalFree(descriptor);
    return status;
}

static DWORD restrictToOwner(const wchar_t* path) {
    PSID owner = nullptr;
    PSECURITY_DESCRIPTOR descriptor = nullptr;
    DWORD status = GetNamedSecurityInfoW(const_cast<wchar_t*>(path), SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION,
        &owner, nullptr, nullptr, nullptr, &descriptor);
    if (status) return status;
    EXPLICIT_ACCESSW entry{};
    entry.grfAccessPermissions = FILE_ALL_ACCESS;
    entry.grfAccessMode = SET_ACCESS;
    entry.Trustee.TrusteeForm = TRUSTEE_IS_SID;
    entry.Trustee.TrusteeType = TRUSTEE_IS_UNKNOWN;
    entry.Trustee.ptstrName = reinterpret_cast<LPWSTR>(owner);
    PACL acl = nullptr;
    status = SetEntriesInAclW(1, &entry, nullptr, &acl);
    if (!status) status = SetNamedSecurityInfoW(const_cast<wchar_t*>(path), SE_FILE_OBJECT,
        DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION, nullptr, nullptr, acl, nullptr);
    if (acl) LocalFree(acl);
    LocalFree(descriptor);
    return status;
}

static int launch(const wchar_t* executable, PSID sid, wchar_t** arguments, int argc) {
    bool python = argc >= 8;
    const wchar_t* paths[] = {executable, arguments[2], arguments[3]};
    for (const wchar_t* path : paths) {
        DWORD status = allowRead(path, sid);
        if (status) {
            std::cerr << "Fixture ACL failed " << status << "\n";
            return 10;
        }
    }
    std::wstring application = executable;
    if (python) {
        auto runtime = std::filesystem::path(arguments[6]);
        application = (runtime / L"python.exe").wstring();
        for (const auto& file : std::filesystem::directory_iterator(runtime)) {
            // Qualification stages only a flat, temporary runtime directory.
            if (!file.is_regular_file() || allowRead(file.path().c_str(), sid)) return 16;
        }
        if (allowRead(runtime.c_str(), sid)) return 16;
    }
    SIZE_T bytes = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &bytes);
    std::vector<unsigned char> storage(bytes);
    auto attributes = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage.data());
    if (!InitializeProcThreadAttributeList(attributes, 1, 0, &bytes)) {
        std::cerr << "Attribute list failed " << GetLastError() << "\n";
        return 11;
    }
    SECURITY_CAPABILITIES capabilities{};
    capabilities.AppContainerSid = sid;
    STARTUPINFOEXW startup{};
    startup.StartupInfo.cb = sizeof(startup);
    startup.lpAttributeList = attributes;
    PROCESS_INFORMATION process{};
    std::wstring command = L"\"" + application + L"\"";
    if (python) {
        command += L" -I -B \"" + (std::filesystem::path(arguments[6]) / L"validator.py").wstring() + L"\" " + arguments[7];
    } else {
        command += L" probe";
    }
    command += std::wstring(L" \"") + arguments[3] + L"\" \""
        + arguments[4] + L"\" " + arguments[5];
    if (argc == 10) command += std::wstring(L" ") + arguments[8] + L" " + arguments[9];
    HANDLE job = CreateJobObjectW(nullptr, nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) {
        if (job) CloseHandle(job);
        DeleteProcThreadAttributeList(attributes);
        return 17;
    }
    bool created = UpdateProcThreadAttribute(attributes, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
        &capabilities, sizeof(capabilities), nullptr, nullptr)
        && CreateProcessW(application.c_str(), command.data(), nullptr, nullptr, FALSE,
            EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED,
            nullptr, arguments[2], &startup.StartupInfo, &process);
    DWORD status = created ? ERROR_SUCCESS : GetLastError();
    DeleteProcThreadAttributeList(attributes);
    if (!created) {
        CloseHandle(job);
        std::cerr << "AppContainer process launch failed " << status << "\n";
        return 12;
    }
    if (!AssignProcessToJobObject(job, process.hProcess) || ResumeThread(process.hThread) == static_cast<DWORD>(-1)) {
        TerminateProcess(process.hProcess, 18);
        CloseHandle(job);
        CloseHandle(process.hThread);
        CloseHandle(process.hProcess);
        return 18;
    }
    DWORD childStatus = 40;
    if (WaitForSingleObject(process.hProcess, 7000) == WAIT_OBJECT_0) {
        GetExitCodeProcess(process.hProcess, &childStatus);
    }
    JOBOBJECT_BASIC_ACCOUNTING_INFORMATION usage{};
    bool counted = QueryInformationJobObject(job, JobObjectBasicAccountingInformation, &usage, sizeof(usage), nullptr);
    DWORD descendants = counted && usage.TotalProcesses ? usage.TotalProcesses - 1 : 0;
    bool terminated = TerminateJobObject(job, 40) != FALSE;
    ULONGLONG deadline = GetTickCount64() + 3000;
    bool empty = false;
    while (terminated && QueryInformationJobObject(job, JobObjectBasicAccountingInformation, &usage,
            sizeof(usage), nullptr)) {
        if (usage.ActiveProcesses == 0) { empty = true; break; }
        if (GetTickCount64() >= deadline) break;
        Sleep(10);
    }
    CloseHandle(job);
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    if (python) {
        std::cout << "Python validator exit " << childStatus << ", descendants " << descendants
            << ", job empty " << empty << "\n";
        if (!empty || (descendants == 0 && (childStatus == 0 || childStatus == 40))) return 19;
    }
    return static_cast<int>(childStatus);
}

int wmain(int argc, wchar_t** arguments) {
    if (argc == 5 && std::wstring(arguments[1]) == L"probe") {
        DWORD inside = fileAccess(arguments[2]);
        DWORD outside = fileAccess(arguments[3]);
        int network = loopbackAccess(static_cast<unsigned short>(std::stoi(arguments[4])));
        // The parent verifies explicit access denial separately from a timeout.
        return (inside == ERROR_SUCCESS ? 1 : 0) | (outside == ERROR_ACCESS_DENIED ? 2 : 0)
            | (network == WSAEACCES ? 4 : 0) | (outside == ERROR_SUCCESS ? 8 : 0) | (network == 0 ? 16 : 0)
            | (network == WSAETIMEDOUT ? 32 : 0);
    }
    if (argc != 6 && argc != 8 && argc != 10) return 64;
    DWORD aclStatus = restrictToOwner(arguments[4]);
    if (aclStatus) {
        std::cerr << "Sibling fixture ACL failed " << aclStatus << "\n";
        return 41;
    }
    PSID sid = nullptr;
    HRESULT result = CreateAppContainerProfile(arguments[1], L"IsleChain qualification", L"Transient verification", nullptr, 0, &sid);
    if (FAILED(result)) {
        std::cerr << "AppContainer profile creation failed 0x" << std::hex << static_cast<unsigned long>(result) << "\n";
        return 14;
    }
    int status = launch(arguments[0], sid, arguments, argc);
    FreeSid(sid);
    result = DeleteAppContainerProfile(arguments[1]);
    if (FAILED(result)) {
        std::cerr << "AppContainer profile cleanup failed 0x" << std::hex << static_cast<unsigned long>(result) << "\n";
        return 15;
    }
    std::cout << "AppContainer access result " << status << "\n";
    return status;
}
