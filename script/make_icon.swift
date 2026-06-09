#!/usr/bin/env swift
// Renders an SF Symbol over a gradient background into the PNG sizes
// macOS needs for an .iconset, ready to be turned into .icns by `iconutil`.
//
// Usage: swift script/make_icon.swift <output-iconset-dir>

import AppKit
import CoreGraphics
import Foundation

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write("usage: make_icon.swift <iconset-dir>\n".data(using: .utf8)!)
    exit(2)
}

let iconsetDir = URL(fileURLWithPath: CommandLine.arguments[1])
try? FileManager.default.createDirectory(at: iconsetDir, withIntermediateDirectories: true)

// Match Palette.portfolio in the app (cyan) with a darker cyan for contrast.
let topColor = NSColor(red: 0.36, green: 0.78, blue: 0.98, alpha: 1.0)
let bottomColor = NSColor(red: 0.08, green: 0.22, blue: 0.45, alpha: 1.0)

func renderIcon(size: Int) -> NSBitmapImageRep {
    let pixelSize = NSSize(width: size, height: size)
    let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: size,
        pixelsHigh: size,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 32
    )!
    rep.size = pixelSize

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    defer { NSGraphicsContext.restoreGraphicsState() }

    let rect = NSRect(origin: .zero, size: pixelSize)
    // macOS app icons need a "squircle" shape with the standard ~22.37% corner radius.
    let cornerRadius = CGFloat(size) * 0.2237
    let mask = NSBezierPath(roundedRect: rect, xRadius: cornerRadius, yRadius: cornerRadius)
    mask.addClip()

    // Background gradient.
    let gradient = NSGradient(colors: [topColor, bottomColor])!
    gradient.draw(in: rect, angle: -90)

    // Subtle inner highlight at the top.
    let highlight = NSGradient(colors: [
        NSColor(white: 1.0, alpha: 0.18),
        NSColor(white: 1.0, alpha: 0.0)
    ])!
    highlight.draw(in: rect, angle: -90)

    // Render the SF Symbol.
    let config = NSImage.SymbolConfiguration(pointSize: CGFloat(size) * 0.58, weight: .semibold)
    if let glyph = NSImage(systemSymbolName: "brain.head.profile", accessibilityDescription: nil)?
        .withSymbolConfiguration(config) {
        let glyphSize = glyph.size
        let drawRect = NSRect(
            x: (rect.width - glyphSize.width) / 2,
            y: (rect.height - glyphSize.height) / 2,
            width: glyphSize.width,
            height: glyphSize.height
        )
        // Tint white.
        let tinted = NSImage(size: glyph.size, flipped: false) { bounds in
            glyph.draw(in: bounds)
            NSColor.white.set()
            bounds.fill(using: .sourceAtop)
            return true
        }
        tinted.draw(in: drawRect, from: .zero, operation: .sourceOver, fraction: 0.96)
    }

    return rep
}

let entries: [(name: String, size: Int)] = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]

for entry in entries {
    let rep = renderIcon(size: entry.size)
    guard let data = rep.representation(using: .png, properties: [:]) else {
        FileHandle.standardError.write("failed to encode \(entry.name)\n".data(using: .utf8)!)
        exit(1)
    }
    try data.write(to: iconsetDir.appendingPathComponent(entry.name))
}

print("wrote icons to \(iconsetDir.path)")
