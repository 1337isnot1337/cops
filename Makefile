CC ?= cc
CPPFLAGS ?=
CFLAGS ?= -O2
BINDIR ?= $(HOME)/.local/bin

# Standard Linux build; use installed libraries for matching native operations.
ifneq ($(shell pkg-config --atleast-version=2.14 jansson 2>/dev/null && echo yes),)
EDIT_HOOK = build/cops-after-edit
NATIVE_CFLAGS += -DCOPS_JANSSON $(shell pkg-config --cflags jansson)
NATIVE_LIBS += $(shell pkg-config --libs jansson)
ifneq ($(shell pkg-config --atleast-version=7.63.0 libcurl 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_MAIL
NATIVE_LIBS += -ldl
MAIL_PLUGIN = build/mail_transport.so
MAIL_CFLAGS = $(shell pkg-config --cflags jansson libcurl)
MAIL_LIBS = $(shell pkg-config --libs jansson libcurl)
endif
endif
ifneq ($(shell pkg-config --exists libcrypto 2>/dev/null && echo yes),)
NATIVE_CFLAGS += -DCOPS_CRYPTO
NATIVE_LIBS += -ldl
HASH_PLUGIN = build/hash.so
HASH_CFLAGS = $(shell pkg-config --cflags libcrypto)
HASH_LIBS = $(shell pkg-config --libs libcrypto)
endif

.PHONY: all install install-reader install-context install-filters install-edit-hook
all: build/cops build/cops-read $(EDIT_HOOK)

build/commands.inc: native/generate.py $(wildcard cops*.py)
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; python3 native/generate.py > "$$tmp"; mv "$$tmp" "$@"

build/mail_transport.so: native/mail_transport.c Makefile
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) $(MAIL_CFLAGS) -std=c17 -Wall -Wextra -Wpedantic -fPIC -shared $< $(LDFLAGS) $(MAIL_LIBS) -o "$$tmp"; mv "$$tmp" "$@"

build/hash.so: native/hash.c Makefile
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) $(HASH_CFLAGS) -std=c17 -Wall -Wextra -Wpedantic -fPIC -shared $< $(LDFLAGS) $(HASH_LIBS) -o "$$tmp"; mv "$$tmp" "$@"

build/cops: native/cops.c $(wildcard native/*.inc) Makefile build/commands.inc | $(MAIL_PLUGIN) $(HASH_PLUGIN)
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) $(NATIVE_CFLAGS) -std=c17 -Wall -Wextra -Wpedantic -Ibuild $< $(LDFLAGS) $(NATIVE_LIBS) -o "$$tmp"; mv "$$tmp" "$@"

build/cops-after-edit: native/edit_feedback.c Makefile
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $(shell pkg-config --cflags jansson) $< $(LDFLAGS) $(shell pkg-config --libs jansson) -o "$$tmp"; mv "$$tmp" "$@"

build/cops-read: native/source_read.c Makefile
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $< $(LDFLAGS) -o "$$tmp"; mv "$$tmp" "$@"

build/cops-context: native/context_output.c native/context_blocks.inc native/context_ls.inc Makefile
	@mkdir -p build
	@set -e; tmp="$@.$$$$"; trap 'rm -f "$$tmp"' EXIT; $(CC) $(CPPFLAGS) $(CFLAGS) -std=c17 -Wall -Wextra -Wpedantic $< $(LDFLAGS) -o "$$tmp"; mv "$$tmp" "$@"

install: build/cops build/cops-read $(EDIT_HOOK)
	@test ! -e "$(BINDIR)/cops-read" && test ! -L "$(BINDIR)/cops-read" || test "$$(readlink -f "$(BINDIR)/cops-read")" = "$$(realpath build/cops-read)"
	./cops.py link "$(BINDIR)" --native
	@test "$$(readlink -f "$(BINDIR)/cops-read")" = "$$(realpath build/cops-read)" || ln -sT -- "$$(realpath build/cops-read)" "$(BINDIR)/cops-read"

install-reader: shortcut := r
install-reader: build/cops-read
install-context: shortcut := g
install-context: build/cops-context
install-reader install-context:
	@test "$(origin BINDIR)" != file && test -n "$(BINDIR)" || { echo 'specify BINDIR for the agent command $(shortcut)' >&2; exit 2; }
	@mkdir -p -- "$(BINDIR)"
	@target="$$(realpath $<)"; link="$(BINDIR)/$(shortcut)"; \
	ln -sT -- "$$target" "$$link" 2>/dev/null || \
	{ test -L "$$link" && test "$$(readlink -e -- "$$link")" = "$$target"; } || \
	{ echo "command name already in use: $$link" >&2; exit 1; }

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
