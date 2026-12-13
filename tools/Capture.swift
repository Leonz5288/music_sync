import Foundation
import ScreenCaptureKit
import CoreMedia

final class Sink: NSObject, SCStreamOutput {
    let file: FileHandle
    var count = 0
    init(_ path: String) throws {
        guard !FileManager.default.fileExists(atPath: path), FileManager.default.createFile(atPath: path, contents: nil) else { throw CocoaError(.fileWriteFileExists) }
        file = try FileHandle(forWritingTo: URL(fileURLWithPath: path))
    }
    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, let fmt = sample.formatDescription?.audioStreamBasicDescription else {return}
        if count == 0 { print(fmt); fflush(stdout) }
        do {
            try sample.withAudioBufferList { list, _ in
                let n = sample.numSamples
                guard fmt.mBitsPerChannel == 32, fmt.mChannelsPerFrame == 2, fmt.mSampleRate == 48000 else {return}
                var data = [Float](repeating: 0, count:n*2)
                for c in 0..<2 {
                    let buf = list.count == 2 ? list[c] : list[0]
                    guard let src = buf.mData?.assumingMemoryBound(to: Float.self) else {return}
                    for i in 0..<n { data[2*i+c] = src[list.count == 2 ? i : 2*i+c] }
                }
                try data.withUnsafeBytes { try file.write(contentsOf: $0) }
                count += n
            }
        } catch { print(error); exit(2) }
    }
}
@main struct Main {
    static func main() async throws {
        guard CommandLine.arguments.count == 3,
              let seconds = UInt64(CommandLine.arguments[2]), (1...86400).contains(seconds)
        else { throw CocoaError(.fileReadInvalidFileName) }
        let content = try await SCShareableContent.excludingDesktopWindows(true,onScreenWindowsOnly:false)
        let apps = content.applications.filter { $0.bundleIdentifier == "com.spotify.client" }
        guard !apps.isEmpty, let display = content.displays.first else {print("Spotify unavailable");return}
        let config = SCStreamConfiguration()
        config.capturesAudio = true
        config.channelCount = 2
        config.sampleRate = 48000
        config.width = 2
        config.height = 2
        config.minimumFrameInterval = CMTime(value: 1,timescale: 1)
        let filter = SCContentFilter(display:display, including:apps,exceptingWindows:[])
        let stream = SCStream(filter:filter, configuration:config,delegate:nil)
        let sink = try Sink(CommandLine.arguments[1])
        try stream.addStreamOutput(sink,type:.audio,sampleHandlerQueue:DispatchQueue(label:"spotify"))
        try await stream.startCapture()
        print("ready");fflush(stdout)
        try await Task.sleep(nanoseconds: seconds * 1000000000)
        try await stream.stopCapture()
        print(sink.count)
    }
}
