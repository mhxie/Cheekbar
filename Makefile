.build/Cheekbar: Panel.swift
	mkdir -p .build
	MACOSX_DEPLOYMENT_TARGET=14.0 xcrun swiftc -O -module-cache-path .build/modules Panel.swift -o $@.new
	mv $@.new $@
