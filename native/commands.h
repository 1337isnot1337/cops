/* Shared layout of the generated command tables and their native readers. */
#include <stddef.h>

struct entry {
    int id;
    unsigned short search, brief, full, help;
    const char *name;
};
struct menu {
    const char *name, *children, *help;
};
struct flag_row {
    unsigned short id, index;
};
struct tool_name {
    const char *word;
    size_t index;
};

extern const char frame_guide[], positional_frame_guide[], root_help[], full_help[], groups[];
extern const char *const flag_text[];
extern const struct entry entries[];
extern const struct menu menus[];
extern const struct flag_row flag_rows[];
extern const struct tool_name tool_names[];
extern const size_t entries_count, menus_count, flag_rows_count, tool_names_count;
