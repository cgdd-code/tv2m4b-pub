// Prüft eine M4B-Datei mit Apples AVFoundation – also genau so, wie
// Apple Books / Apple Podcasts die Kapitel und Kapitelbilder sehen.
// Aufruf: swift scripts/verify_chapters.swift <datei.m4b>
import AVFoundation
import Foundation

let path = CommandLine.arguments[1]
let asset = AVURLAsset(url: URL(fileURLWithPath: path))
let sema = DispatchSemaphore(value: 0)
Task {
    do {
        let dur = try await asset.load(.duration)
        print("Dauer: \(String(format: "%.2f", dur.seconds)) s")
        let locales = try await asset.load(.availableChapterLocales)
        let locale = locales.first ?? Locale.current
        let groups = try await asset.loadChapterMetadataGroups(withTitleLocale: locale,
            containingItemsWithCommonKeys: [.commonKeyArtwork])
        print("Kapitel: \(groups.count)")
        for g in groups {
            var title = "?"
            var art = 0
            for item in g.items {
                if item.commonKey == .commonKeyTitle { title = (try? await item.load(.stringValue)) ?? "?" }
                if item.commonKey == .commonKeyArtwork { art = ((try? await item.load(.dataValue)) ?? Data()).count }
            }
            print(String(format: "%8.2f  %6d Byte Bild  %@", g.timeRange.start.seconds, art, title))
        }
        let meta = try await asset.load(.commonMetadata)
        for m in meta {
            let str = try? await m.load(.stringValue)
            let dat = try? await m.load(.dataValue)
            let v = str ?? "<\((dat ?? Data()).count) Byte>"
            print("Meta \(m.commonKey?.rawValue ?? "-"): \(v.prefix(60))")
        }
    } catch { print("FEHLER: \(error)") }
    sema.signal()
}
sema.wait()
