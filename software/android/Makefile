# Builds the native Android shell that hosts the packaged web app.
# Everything is framework-only: no Gradle, no AndroidX, no network at runtime.

ROOT := ../..
SDK ?= $(HOME)/Android/sdk
BUILD_TOOLS ?= $(SDK)/build-tools/36.0.0
PLATFORM ?= $(SDK)/platforms/android-35/android.jar
# Prefer an explicit JAVA_HOME, then the first JDK 21 on this host.
JAVA_BIN := $(firstword $(if $(JAVA_HOME),$(wildcard $(JAVA_HOME)/bin),) $(wildcard /usr/lib/jvm/java-21-openjdk*/bin))
ifneq ($(JAVA_BIN),)
export PATH := $(JAVA_BIN):$(PATH)
endif
AAPT2 := $(BUILD_TOOLS)/aapt2
D8 := $(BUILD_TOOLS)/d8
ZIPALIGN := $(BUILD_TOOLS)/zipalign
APKSIGNER := $(BUILD_TOOLS)/apksigner

KEYSTORE ?= $(HOME)/.config/chameleon-app/release.jks
KEY_ALIAS ?= chameleon
VERSION_CODE ?= 1
VERSION_NAME ?= 1.0

OUT := .build
SITE := $(ROOT)/.cache/web/assets/site
ASSETS := assets/www
DIST := dist

.PHONY: all sdk-check web assets gen classes dex package apk install run clean keystore

all: apk

sdk-check:
	@test -f "$(PLATFORM)" || { echo "missing $(PLATFORM)"; echo "run scripts/install-sdk.sh"; exit 1; }
	@test -x "$(AAPT2)" || { echo "missing $(AAPT2)"; echo "run scripts/install-sdk.sh"; exit 1; }
	@javac -version 2>&1 | grep -q '^javac 21\.' || { echo "need JDK 21, found '$$(javac -version 2>&1)' (JAVA_HOME=$(JAVA_HOME))"; exit 1; }

web:
	@test -f "$(SITE)/index.html" || { echo "missing $(SITE)"; echo "run: cd $(ROOT) && ./dev build"; exit 1; }
	rm -rf "$(OUT)/site"
	python3 "$(ROOT)/resource/tools/prepare_hosted_web.py" --output "$(OUT)/site"

assets: web
	rm -rf "$(ASSETS)"
	mkdir -p assets
	cp -R --no-preserve=mode,ownership "$(OUT)/site" "$(ASSETS)"

gen: sdk-check assets
	mkdir -p "$(OUT)/gen"
	"$(AAPT2)" compile --dir res -o "$(OUT)/res.zip"
	"$(AAPT2)" link -o "$(OUT)/base.apk" -I "$(PLATFORM)" \
		--manifest AndroidManifest.xml --min-sdk-version 31 --target-sdk-version 35 \
		--version-code "$(VERSION_CODE)" --version-name "$(VERSION_NAME)" \
		--java "$(OUT)/gen" -R "$(OUT)/res.zip" -A assets --auto-add-overlay

classes: gen
	mkdir -p "$(OUT)/classes"
	javac -source 17 -target 17 -Xlint:-options -classpath "$(PLATFORM)" -d "$(OUT)/classes" \
		$(shell find java -name '*.java') $(shell find "$(OUT)/gen" -name 'R.java')

dex: classes
	mkdir -p "$(OUT)/dex"
	find "$(OUT)/classes" -name '*.class' -print0 | xargs -0 "$(D8)" --release --lib "$(PLATFORM)" --min-api 31 --output "$(OUT)/dex"

package: dex
	cp "$(OUT)/base.apk" "$(OUT)/unsigned.apk"
	(cd "$(OUT)/dex" && zip -q "../unsigned.apk" classes.dex)
	"$(ZIPALIGN)" -f 4 "$(OUT)/unsigned.apk" "$(OUT)/aligned.apk"

keystore:
	@test -f "$(KEYSTORE)" || { mkdir -p "$(dir $(KEYSTORE))"; \
		keytool -genkeypair -keystore "$(KEYSTORE)" -alias "$(KEY_ALIAS)" -keyalg RSA \
		-keysize 4096 -validity 10000 -storepass:env CU_KEYSTORE_PASS -keypass:env CU_KEYSTORE_PASS \
		-dname "CN=Chameleon Web, O=local, C=TH"; }

apk: package keystore
	@test -n "$$CU_KEYSTORE_PASS" || { echo "set CU_KEYSTORE_PASS"; exit 1; }
	mkdir -p "$(DIST)"
	"$(APKSIGNER)" sign --ks "$(KEYSTORE)" --ks-key-alias "$(KEY_ALIAS)" \
		--ks-pass env:CU_KEYSTORE_PASS --key-pass env:CU_KEYSTORE_PASS \
		--out "$(DIST)/unleashed-web.apk" "$(OUT)/aligned.apk"
	"$(APKSIGNER)" verify --print-certs "$(DIST)/unleashed-web.apk"
	"$(BUILD_TOOLS)/aapt2" dump badging "$(DIST)/unleashed-web.apk" | head -3

install: apk
	adb install -r "$(DIST)/unleashed-web.apk"

run: install
	adb shell am start -n dev.unleashed.webapp/.MainActivity

clean:
	rm -rf "$(OUT)" "$(DIST)" "$(ASSETS)"
