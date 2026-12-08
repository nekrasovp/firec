CC ?= cc
CFLAGS ?= -O2 -std=c11 -Wall -Wextra -Wpedantic
TEST_BINARIES := tests/test_temperature tests/test_ui
VERSION ?= dev
PLATFORM ?= local
DIST_DIR ?= dist
PREFIX ?= /usr/local
BINDIR ?= $(PREFIX)/bin
OMARCHY_PLUGIN_VALIDATE ?= omarchy plugin validate
DOCKER ?= docker
DOCKER_CONTEXT ?=
DOCKER_CONTEXT_ARG := $(if $(DOCKER_CONTEXT),--context $(DOCKER_CONTEXT))
OMARCHY_DOCKER_IMAGE ?= firec-omarchy-compat:local

.PHONY: all clean dist install preview preview-omz test test-omarchy test-omarchy-docker test-omz

all: fire

fire: fire.c temperature.c temperature.h ui.c ui.h fireplace_frames.h
	$(CC) $(CPPFLAGS) $(CFLAGS) fire.c temperature.c ui.c $(LDFLAGS) -o $@

install: fire
	mkdir -p "$(DESTDIR)$(BINDIR)"
	install -m 755 fire "$(DESTDIR)$(BINDIR)/fire"

preview: fire
	python3 tools/generate_readme_gif.py ./fire assets/fireplace.gif

preview-omz: fire
	FIREC_BIN="$(CURDIR)/fire" python3 tools/generate_readme_gif.py \
		/usr/bin/zsh assets/omz-fireplace.gif \
		--argument=contrib/oh-my-zsh/fireplace.zsh --seconds=4

dist: fire
	python3 tools/package_release.py \
		--binary ./fire \
		--version "$(VERSION)" \
		--platform "$(PLATFORM)" \
		--output-dir "$(DIST_DIR)"

tests/test_temperature: tests/test_temperature.c temperature.c temperature.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -I. tests/test_temperature.c temperature.c $(LDFLAGS) -o $@

tests/test_ui: tests/test_ui.c ui.c ui.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -I. tests/test_ui.c ui.c $(LDFLAGS) -o $@

test: fire $(TEST_BINARIES)
	./tests/test_temperature
	./tests/test_ui
	python3 tests/test_shellsaver.py ./fire
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_omarchy_bridge.py ./fire
	python3 tests/test_package_release.py

test-omarchy: fire
	PYTHONDONTWRITEBYTECODE=1 python3 tests/test_omarchy_bridge.py ./fire
	$(OMARCHY_PLUGIN_VALIDATE) .

test-omarchy-docker:
	$(DOCKER) $(DOCKER_CONTEXT_ARG) build \
		--file contrib/omarchy/Dockerfile \
		--tag $(OMARCHY_DOCKER_IMAGE) .
	$(DOCKER) $(DOCKER_CONTEXT_ARG) run --rm \
		--init \
		--network none \
		--read-only \
		--tmpfs /tmp:rw,nosuid,nodev,size=64m \
		--cap-drop ALL \
		--security-opt no-new-privileges \
		$(OMARCHY_DOCKER_IMAGE)

test-omz: fire
	zsh -n contrib/oh-my-zsh/fireplace.zsh tests/test_omz_fireplace.zsh
	zsh tests/test_omz_fireplace.zsh

clean:
	rm -f fire $(TEST_BINARIES)
