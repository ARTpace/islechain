// Fixed JSON syntax check using an ephemeral no-capability AppContainer.
#include <windows.h>
#include <aclapi.h>
#include <userenv.h>
#include <filesystem>
#include <string>
#include <vector>

static bool grantRead(const std::filesystem::path& path, PSID sid) {
    PACL original = nullptr;
    PSECURITY_DESCRIPTOR descriptor = nullptr;
    auto name = path.wstring();
    DWORD status = GetNamedSecurityInfoW(name.data(), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION,
        nullptr, nullptr, &original, nullptr, &descriptor);
    if (status) return false;
    EXPLICIT_ACCESSW entry{};
    entry.grfAccessPermissions = GENERIC_READ | GENERIC_EXECUTE;
    entry.grfAccessMode = GRANT_ACCESS;
    entry.Trustee.TrusteeForm = TRUSTEE_IS_SID;
    entry.Trustee.ptstrName = reinterpret_cast<LPWSTR>(sid);
    PACL acl = nullptr;
    status = SetEntriesInAclW(1, &entry, original, &acl);
    if (!status) status = SetNamedSecurityInfoW(name.data(), SE_FILE_OBJECT, DACL_SECURITY_INFORMATION,
        nullptr, nullptr, acl, nullptr);
    if (acl) LocalFree(acl);
    LocalFree(descriptor);
    return !status;
}

static int validate(const std::filesystem::path& cwd, PSID sid) {
    const auto directoryAttributes = GetFileAttributesW(cwd.c_str());
    if (directoryAttributes == INVALID_FILE_ATTRIBUTES || (directoryAttributes & FILE_ATTRIBUTE_REPARSE_POINT)
            || !grantRead(cwd, sid)) return 10;
    const wchar_t* names[] = {L"python.exe", L"python313.dll", L"python313.zip", L"python313._pth",
        L"vcruntime140.dll", L"vcruntime140_1.dll", L"input.json"};
    for (const auto* name : names) {
        const auto file = cwd / name;
        DWORD attributes = GetFileAttributesW(file.c_str());
        if (attributes == INVALID_FILE_ATTRIBUTES || (attributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))
                || !grantRead(file, sid)) return 10;
    }
    HANDLE job = CreateJobObjectW(nullptr, nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job || !SetInformationJobObject(job, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) {
        if (job) CloseHandle(job);
        return 11;
    }
    SIZE_T bytes = 0;
    InitializeProcThreadAttributeList(nullptr, 1, 0, &bytes);
    std::vector<unsigned char> storage(bytes);
    auto attributes = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage.data());
    if (!InitializeProcThreadAttributeList(attributes, 1, 0, &bytes)) {
        CloseHandle(job);
        return 12;
    }
    SECURITY_CAPABILITIES capabilities{};
    capabilities.AppContainerSid = sid;
    STARTUPINFOEXW startup{};
    startup.StartupInfo.cb = sizeof(startup);
    startup.lpAttributeList = attributes;
    PROCESS_INFORMATION process{};
    const auto application = cwd / L"python.exe";
    std::wstring command = L"\"" + application.wstring() + L"\" -I -S -B -c "
        L"\"import json,sys\ndata=open('input.json','rb').read(16001)\nif len(data)>16000: sys.exit(23)\ntry:\n json.loads(data)\n"
        L"except (ValueError,RecursionError):\n sys.exit(23)\n\"";
    bool created = UpdateProcThreadAttribute(attributes, 0, PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
        &capabilities, sizeof(capabilities), nullptr, nullptr)
        && CreateProcessW(application.c_str(), command.data(), nullptr, nullptr, FALSE,
            EXTENDED_STARTUPINFO_PRESENT | CREATE_SUSPENDED, nullptr, cwd.c_str(), &startup.StartupInfo, &process);
    DeleteProcThreadAttributeList(attributes);
    if (!created) {
        CloseHandle(job);
        return 13;
    }
    DWORD result = 14;
    if (!AssignProcessToJobObject(job, process.hProcess)
            || ResumeThread(process.hThread) == static_cast<DWORD>(-1)) {
        TerminateProcess(process.hProcess, result);
    } else if (WaitForSingleObject(process.hProcess, 4000) == WAIT_OBJECT_0) {
        DWORD status;
        if (GetExitCodeProcess(process.hProcess, &status) && (status == 0 || status == 23)) result = status;
    }
    CloseHandle(job);
    WaitForSingleObject(process.hProcess, 1000);
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return static_cast<int>(result);
}

int wmain(int argc, wchar_t**) {
    if (argc != 1) return 64;
    const auto cwd = std::filesystem::current_path();
    if (cwd.filename().wstring().rfind(L"islechain-validate-json-", 0) != 0) return 64;
    const auto name = L"IsleChainJson-" + std::to_wstring(GetCurrentProcessId()) + L"-" + std::to_wstring(GetTickCount64());
    PSID sid = nullptr;
    if (FAILED(CreateAppContainerProfile(name.c_str(), L"IsleChain JSON validation", L"Temporary validation", nullptr, 0, &sid))) return 15;
    int status = 16;
    try { status = validate(cwd, sid); } catch (const std::filesystem::filesystem_error&) {}
    FreeSid(sid);
    if (FAILED(DeleteAppContainerProfile(name.c_str()))) return 16;
    return status;
}
