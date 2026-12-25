CC ?= cc
CPPFLAGS ?=
CFLAGS ?= -O2
BINDIR ?= $(HOME)/.local/bin

# Track options separately from source timestamps. Compare only requested
# targets, including for make -q. A failed compile leaves its stamp newer
# than the previous output, so a retry with the same options still builds.
build/cops.o.flags: extra_flags = $(NATIVE_CFLAGS)
build/cops.flags: extra_flags = $(NATIVE_CFLAGS) $(LDFLAGS) $(NATIVE_LIBS)
build/mail_transport.so.flags: extra_flags = $(MAIL_CFLAGS) $(LDFLAGS) $(MAIL_LIBS)
build/hash.so.flags: extra_flags = $(HASH_CFLAGS) $(LDFLAGS) $(HASH_LIBS)
build/cops-after-edit.flags: extra_flags = $(shell pkg-config --cflags --libs jansson) $(LDFLAGS)
build/cops-read.flags build/cops-context.flags: extra_flags = $(LDFLAGS)

build_flags = $(CC) $(CPPFLAGS) $(CFLAGS) $(extra_flags)
flag_stamp = printf '%s\n' '$(subst ','"'"',$(build_flags))' | cksum
changed_flags = $(shell $(flag_stamp) | cmp -s - "$@" || echo FORCE)
.PHONY: FORCE
.SECONDEXPANSION:
build/%.flags: $$(changed_flags)
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(flag_stamp) > "$$tmp"; mv "$$tmp" "$@"

ifneq ($(shell uname -s),Linux)
ifneq ($(filter-out build/cops-context install-context,$(if $(MAKECMDGOALS),$(MAKECMDGOALS),all)),)
$(error The full native build requires Linux. Run python3 cops.py with Python 3.11+ instead. See docs/portable.md)
endif
LINK_FLAGS = -s
else
LINK_FLAGS = -sT

# Standard Linux build; use installed libraries for matching native operations.
ifneq ($(shell pkg-config --atleast-version=1.7.0 liblz4 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_LZ4 $(shell pkg-config --cflags liblz4) -DLZ4_PATH='"$(shell pkg-config --variable=libdir liblz4)/liblz4.so"'
NATIVE_LIBS += -ldl
endif
ifneq ($(shell pkg-config --exists md4c libutf8proc 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_MD4C $(shell pkg-config --cflags md4c libutf8proc)
NATIVE_CFLAGS += -DMD4C_PATH='"$(shell pkg-config --variable=libdir md4c)/libmd4c.so"'
NATIVE_CFLAGS += -DUTF8PROC_PATH='"$(shell pkg-config --variable=libdir libutf8proc)/libutf8proc.so"'
NATIVE_LIBS += -ldl
endif
ifneq ($(shell pkg-config --atleast-version=2.14 jansson 2>/dev/null && echo yes),)
EDIT_HOOK = build/cops-after-edit
NATIVE_CFLAGS += -DCOPS_JANSSON $(shell pkg-config --cflags jansson)
NATIVE_LIBS += $(shell pkg-config --libs jansson)
ifneq ($(shell pkg-config --atleast-version=0.13 yyjson 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_YYJSON $(shell pkg-config --cflags yyjson)
NATIVE_CFLAGS += -DYYJSON_PATH='"$(shell pkg-config --variable=libdir yyjson)/libyyjson.so"'
NATIVE_LIBS += -ldl
endif
ifneq ($(shell pkg-config --atleast-version=7.63.0 libcurl 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_MAIL
NATIVE_LIBS += -ldl
MAIL_PLUGIN = build/mail_transport.so
MAIL_CFLAGS = $(shell pkg-config --cflags jansson libcurl)
MAIL_LIBS = $(shell pkg-config --libs jansson libcurl)
endif
endif
ifneq ($(shell pkg-config --atleast-version=4 nettle 2>/dev/null && echo yes),)
HASH_CFLAGS = -DCOPS_NETTLE $(shell pkg-config --cflags nettle)
HASH_LIBS = $(shell pkg-config --libs nettle)
else ifneq ($(shell pkg-config --exists libcrypto 2>/dev/null && echo yes),)
HASH_CFLAGS = $(shell pkg-config --cflags libcrypto)
HASH_LIBS = $(shell pkg-config --libs libcrypto)
endif
ifneq ($(HASH_LIBS),)
NATIVE_CFLAGS += -DCOPS_CRYPTO
NATIVE_LIBS += -ldl
HASH_PLUGIN = build/hash.so
endif
ifneq ($(shell pkg-config --atleast-version=1.2.9 zlib 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_ZLIB $(shell pkg-config --cflags zlib) -DZLIB_PATH='"$(shell pkg-config --variable=libdir zlib)/libz.so"'
NATIVE_LIBS += -ldl
endif

.PHONY: all install install-reader install-filters install-edit-hook
all: build/cops build/cops-read build/worker-index.json $(EDIT_HOOK)

.PHONY: parsers
# Optional, local-only syntax trees. Ordinary CLI use never installs packages.
parsers:
	python3 native/install_parsers.py

build/commands.inc build/commands.c: native/generate.py $(wildcard cops*.py src/cops_*.py) | build/bytecode
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; python3 native/generate.py $(if $(filter build/commands.c,$@),--tables) > "$$tmp"; mv "$$tmp" "$@"

build/worker-index.json: native/worker_index.py $(wildcard cops*.py src/cops_*.py) | build/bytecode
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; python3 native/worker_index.py > "$$tmp"; mv "$$tmp" "$@"

# With PYTHONDONTWRITEBYTECODE set, as in many agent runs, Python reads cached
# bytecode but never saves it, so every process would compile the source again.
build/bytecode: $(wildcard cops*.py src/cops_*.py)
	@mkdir -p build
	@python3 -m compileall -q $? && touch $@

build/mail_transport.so: native/mail_transport.c Makefile build/mail_transport.so.flags
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) $(MAIL_CFLAGS) -std=c17 -Wall -Wextra -Wpedantic -fPIC -shared $< $(LDFLAGS) $(MAIL_LIBS) -o "$$tmp"; mv "$$tmp" "$@"

build/hash.so: native/hash.c native/lines.inc Makefile build/hash.so.flags
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) $(HASH_CFLAGS) -std=c17 -Wall -Wextra -Wpedantic -fPIC -shared $< $(LDFLAGS) $(HASH_LIBS) -o "$$tmp"; mv "$$tmp" "$@"

# A checkout can update timestamps without changing the inputs. Reuse the
# checked output unless -B is in GNU Make's initial group of short flags.
define compile_cached
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp" "$$tmp.sha256"' EXIT; \
	if test -z "$(findstring B,$(firstword -$(MAKEFLAGS)))" && test $(1) "$@" && test -f "$@.sha256" && \
	   sha256sum $^ "$@" | cmp -s "$@.sha256" -; then touch "$@"; exit 0; fi; \
	sha256sum $^ > "$$tmp.sha256"; \
	$(CC) $(CPPFLAGS) $(CFLAGS) $(NATIVE_CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $(2) -o "$$tmp"; \
	mv "$$tmp" "$@"; sha256sum "$@" >> "$$tmp.sha256"; mv "$$tmp.sha256" "$@.sha256"
endef

build/cops.o: native/cops.c $(wildcard native/*.inc) native/commands.h Makefile build/commands.inc build/cops.o.flags
	$(call compile_cached,-f,-Ibuild -c $<)

build/cops: build/cops.o build/commands.c native/commands.h Makefile build/cops.flags | build/worker-index.json $(MAIL_PLUGIN) $(HASH_PLUGIN)
	$(call compile_cached,-x,-Inative build/commands.c $< $(LDFLAGS) $(NATIVE_LIBS))

build/cops-after-edit: native/edit_feedback.c Makefile build/cops-after-edit.flags
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $(shell pkg-config --cflags jansson) $< $(LDFLAGS) $(shell pkg-config --libs jansson) -o "$$tmp"; mv "$$tmp" "$@"

build/cops-read: native/source_read.c native/lines.inc Makefile build/cops-read.flags
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $< $(LDFLAGS) -o "$$tmp"; mv "$$tmp" "$@"

install: all
	@test ! -e "$(BINDIR)/cops-read" && test ! -L "$(BINDIR)/cops-read" || test "$$(readlink -f "$(BINDIR)/cops-read")" = "$$(realpath build/cops-read)"
	./cops.py link "$(BINDIR)" --native
	@test "$$(readlink -f "$(BINDIR)/cops-read")" = "$$(realpath build/cops-read)" || ln -sT -- "$$(realpath build/cops-read)" "$(BINDIR)/cops-read"

install-reader: shortcut := r
install-reader: build/cops-read

install-filters: build/cops-context
	@test -n "$(BINDIR)"
	@mkdir -p -- "$(BINDIR)"
	@set -eu; target="$$(realpath $<)"; \
	valid() { test -L "$$1" && test "$$(readlink -e -- "$$1")" = "$$target"; }; \
	taken() { echo "command name already in use: $$1" >&2; exit 1; }; \
	for name in Paths Blocks Decode List; do \
		link="$(BINDIR)/$$name"; \
		if test -e "$$link" || test -L "$$link"; then valid "$$link" || taken "$$link"; fi; \
	done; \
	for name in Paths Blocks Decode List; do \
		link="$(BINDIR)/$$name"; \
		ln -sT -- "$$target" "$$link" 2>/dev/null || valid "$$link" || taken "$$link"; \
	done

install-edit-hook: build/cops-after-edit
	@mkdir -p -- "$(BINDIR)"
	@target="$$(realpath build/cops-after-edit)"; link="$(BINDIR)/cops-after-edit"; \
	ln -sT -- "$$target" "$$link" 2>/dev/null || \
	{ test -L "$$link" && test "$$(readlink -e -- "$$link")" = "$$target"; } || \
	{ echo "command name already in use: $$link" >&2; exit 1; }
endif

# The standalone formatter needs only C17 and POSIX, including on macOS.
build/cops-context: native/context_output.c native/context_blocks.inc native/context_ls.inc Makefile build/cops-context.flags
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $< $(LDFLAGS) -o "$$tmp"; mv "$$tmp" "$@"

.PHONY: install-context
install-context: shortcut := g
install-context: build/cops-context
install-reader install-context:
	@test "$(origin BINDIR)" != file && test -n "$(BINDIR)" || { echo 'specify BINDIR for the agent command $(shortcut)' >&2; exit 2; }
	@mkdir -p -- "$(BINDIR)"
	@target="$$(pwd -P)/$<"; link="$(BINDIR)/$(shortcut)"; \
	{ test ! -d "$$link" && ln $(LINK_FLAGS) -- "$$target" "$$link" 2>/dev/null; } || \
	{ test -L "$$link" && test "$$link" -ef "$$target"; } || \
	{ echo "command name already in use: $$link" >&2; exit 1; }
