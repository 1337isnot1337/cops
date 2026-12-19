// Independent source coordinates for the header replay in command-previews.md.
#include <clang-c/Index.h>

#include <cstdio>
#include <string>
#include <vector>

struct Header {
    const char *path;
    CXFile file;
};

static std::string name(CXCursor cursor) {
    CXString text = clang_getCursorSpelling(cursor);
    const char *raw = clang_getCString(text);
    std::string word = raw ? raw : "";
    clang_disposeString(text);
    if (word.empty() || (word.front() >= '0' && word.front() <= '9') ||
        word.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_") != std::string::npos)
        return {};
    return word;
}

static unsigned line(CXSourceLocation location, CXFile header) {
    CXFile file = nullptr;
    unsigned row = 0;
    clang_getExpansionLocation(location, &file, &row, nullptr, nullptr);
    return file && clang_File_isEqual(file, header) ? row : 0;
}

static CXChildVisitResult visit(CXCursor cursor, CXCursor, CXClientData data) {
    const Header &header = *static_cast<Header *>(data);
    if (!line(clang_getCursorLocation(cursor), header.file)) return CXChildVisit_Continue;
    if (cursor.kind == CXCursor_CXXMethod && clang_isCursorDefinition(cursor)) {
        auto owner = name(clang_getCursorSemanticParent(cursor));
        auto method = name(cursor);
        if (!owner.empty() && !method.empty()) {
            // A specialization can begin below the template parameter list.
            CXCursor parent = clang_getSpecializedCursorTemplate(cursor);
            CXSourceRange raw = clang_getCursorExtent(cursor);
            CXSourceRange source = clang_Cursor_isNull(parent) ? raw : clang_getCursorExtent(parent);
            unsigned first = line(clang_getRangeStart(source), header.file);
            unsigned last = line(clang_getRangeEnd(source), header.file);
            unsigned start = line(clang_getRangeStart(raw), header.file);
            unsigned end = line(clang_getRangeEnd(raw), header.file);
            // An explicit specialization can refer to a declaration in a
            // different header. Only extend upward over the same body.
            if (!first || first > start || last != end) first = start;
            if (start && end)
                std::printf("%s\t%s.%s\t%u\t%u\t%u\t%u\n", header.path, owner.c_str(), method.c_str(),
                            first, end, start, end);
        }
    }
    return CXChildVisit_Recurse;
}

int main(int argc, char **argv) {
    if (argc < 2) {
        std::fputs("usage: header-ranges HEADER [CLANG-FLAG ...]\n", stderr);
        return 2;
    }
    std::vector<const char *> flags{"-x", "c++", "-std=c++17"};
    flags.insert(flags.end(), argv + 2, argv + argc);
    CXIndex index = clang_createIndex(1, 1);
    CXTranslationUnit unit = clang_parseTranslationUnit(index, argv[1], flags.data(),
                                                        static_cast<int>(flags.size()), nullptr, 0, 0);
    bool ok = unit != nullptr;
    if (unit) {
        for (unsigned i = 0; i < clang_getNumDiagnostics(unit); ++i) {
            CXDiagnostic diagnostic = clang_getDiagnostic(unit, i);
            if (clang_getDiagnosticSeverity(diagnostic) >= CXDiagnostic_Error) ok = false;
            clang_disposeDiagnostic(diagnostic);
        }
        Header header{argv[1], clang_getFile(unit, argv[1])};
        if (ok && header.file) clang_visitChildren(clang_getTranslationUnitCursor(unit), visit, &header);
        else ok = false;
        clang_disposeTranslationUnit(unit);
    }
    clang_disposeIndex(index);
    if (!ok) std::fprintf(stderr, "could not parse %s\n", argv[1]);
    return ok && !std::fflush(stdout) ? 0 : 1;
}
