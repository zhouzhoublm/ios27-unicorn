#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <CoreGraphics/CoreGraphics.h>
#import <mach/mach.h>
#import <mach/mach_time.h>
#import <signal.h>
#import <unistd.h>
#import <dlfcn.h>
#import <stdint.h>
#import <stdio.h>
#import <string.h>
#import <stdlib.h>

// Lightweight serial logger via PongLogUserClient (0x4148, magic 'NTLG').
// Does not consume any GPU client slot.
typedef CFMutableDictionaryRef (*fn_io_service_matching_t)(const char *);
typedef uint32_t (*fn_io_service_get_matching_service_t)(uint32_t, CFMutableDictionaryRef);
typedef int32_t  (*fn_io_service_open_t)(uint32_t, uint32_t, uint32_t, uint32_t *);
typedef int32_t  (*fn_io_connect_call_struct_t)(uint32_t, uint32_t, const void *, size_t, void *, size_t *);
typedef uint32_t (*fn_mach_task_self_t)(void);
typedef int32_t  (*fn_io_object_release_t)(uint32_t);

static uint32_t gLogConn = 0;
static fn_io_connect_call_struct_t gCallStruct = NULL;

static void initSerialLog(void) {
    void *iokit = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_LAZY);
    if (!iokit) return;
    fn_io_service_matching_t matching = (fn_io_service_matching_t)dlsym(iokit, "IOServiceMatching");
    fn_io_service_get_matching_service_t getSvc = (fn_io_service_get_matching_service_t)dlsym(iokit, "IOServiceGetMatchingService");
    fn_io_service_open_t openSvc = (fn_io_service_open_t)dlsym(iokit, "IOServiceOpen");
    fn_io_object_release_t rel = (fn_io_object_release_t)dlsym(iokit, "IOObjectRelease");
    gCallStruct = (fn_io_connect_call_struct_t)dlsym(iokit, "IOConnectCallStructMethod");
    if (!matching || !getSvc || !openSvc || !gCallStruct) return;
    uint32_t svc = getSvc(0, (CFMutableDictionaryRef)(uintptr_t)matching("IOAcceleratorES"));
    if (!svc) return;
    uint32_t conn = 0;
    if (openSvc(svc, mach_task_self(), 0x4148u, &conn) == 0 && conn) {
        gLogConn = conn;
    }
    if (rel) rel(svc);
}

static void serialLog(const char *fmt, ...) {
    char body[210];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(body, sizeof(body), fmt, ap);
    va_end(ap);
    if (n <= 0) return;
    if (n >= (int)sizeof(body)) n = (int)sizeof(body) - 1;
    if (gLogConn && gCallStruct) {
        uint8_t pkt[4 + 210];
        uint32_t magic = 0x4e544c47u; // 'NTLG'
        memcpy(pkt, &magic, 4);
        memcpy(pkt + 4, body, (size_t)n);
        size_t outSz = 0;
        gCallStruct(gLogConn, 0, pkt, (size_t)(4 + n), NULL, &outSz);
    }
    fprintf(stderr, "K60-FPSAPP: %s\n", body);
}

static uint64_t nowUs(void) {
    static mach_timebase_info_data_t tb;
    if (!tb.denom) mach_timebase_info(&tb);
    return (mach_absolute_time() * tb.numer) / tb.denom / 1000ull;
}

static int cmpU64(const void *a, const void *b) {
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return (x > y) - (x < y);
}

@interface FpsViewController : UIViewController
@end

@implementation FpsViewController {
    CADisplayLink *_link;
    UILabel *_fpsLabel;
    UILabel *_statsLabel;
    UILabel *_frameLabel;
    UILabel *_modeLabel;
    CALayer *_sweepBar;
    CALayer *_spinner;
    UIView *_touchDot;
    UIView *_blurContainer;
    UIScrollView *_scrollView;
    NSMutableArray<CALayer *> *_histBars;
    UIButton *_btnPlain;
    UIButton *_btnBlur;
    UIButton *_btnScroll;

    int _mode; // 0=Plain CA, 1=Blur x3, 2=Scroll
    uint64_t _frameCount;
    uint64_t _lastTickUs;
    uint64_t _winStartUs;
    uint64_t _winDts[256];
    int _winCount;
    double _sweepPhase;
    double _histDts[60];
    int _histIdx;
    BOOL _flash;
}

- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor = [UIColor colorWithRed:0.05 green:0.05 blue:0.08 alpha:1.0];

    CGFloat W = self.view.bounds.size.width;
    CGFloat H = self.view.bounds.size.height;
    if (W < 100) { W = 480; H = 1066; }

    // Sweeping vertical bar (makes real panel FPS unmistakable to eyes/camera)
    _sweepBar = [CALayer layer];
    _sweepBar.backgroundColor = [UIColor colorWithRed:0.0 green:1.0 blue:0.45 alpha:0.9].CGColor;
    _sweepBar.frame = CGRectMake(0, 140, 18, H - 300);
    [self.view.layer addSublayer:_sweepBar];

    // Rotating bright square
    _spinner = [CALayer layer];
    _spinner.backgroundColor = [UIColor colorWithRed:0.15 green:0.65 blue:1.0 alpha:1.0].CGColor;
    _spinner.cornerRadius = 18;
    _spinner.bounds = CGRectMake(0, 0, 120, 120);
    _spinner.position = CGPointMake(W * 0.5, H * 0.45);
    [self.view.layer addSublayer:_spinner];

    // Huge FPS label
    _fpsLabel = [[UILabel alloc] initWithFrame:CGRectMake(16, 62, W - 32, 76)];
    _fpsLabel.textColor = [UIColor whiteColor];
    _fpsLabel.font = [UIFont monospacedDigitSystemFontOfSize:60 weight:UIFontWeightBold];
    _fpsLabel.textAlignment = NSTextAlignmentCenter;
    _fpsLabel.text = @"--.- FPS";
    [self.view addSubview:_fpsLabel];

    _statsLabel = [[UILabel alloc] initWithFrame:CGRectMake(16, 138, W - 32, 28)];
    _statsLabel.textColor = [UIColor colorWithWhite:0.85 alpha:1.0];
    _statsLabel.font = [UIFont monospacedDigitSystemFontOfSize:14 weight:UIFontWeightMedium];
    _statsLabel.textAlignment = NSTextAlignmentCenter;
    _statsLabel.text = @"Waiting for CADisplayLink...";
    [self.view addSubview:_statsLabel];

    _frameLabel = [[UILabel alloc] initWithFrame:CGRectMake(16, 166, W - 32, 24)];
    _frameLabel.textColor = [UIColor colorWithRed:1.0 green:0.85 blue:0.2 alpha:1.0];
    _frameLabel.font = [UIFont monospacedDigitSystemFontOfSize:15 weight:UIFontWeightSemibold];
    _frameLabel.textAlignment = NSTextAlignmentCenter;
    _frameLabel.text = @"#0";
    [self.view addSubview:_frameLabel];

    _modeLabel = [[UILabel alloc] initWithFrame:CGRectMake(16, 192, W - 32, 22)];
    _modeLabel.textColor = [UIColor colorWithRed:0.4 green:0.9 blue:1.0 alpha:1.0];
    _modeLabel.font = [UIFont systemFontOfSize:13 weight:UIFontWeightSemibold];
    _modeLabel.textAlignment = NSTextAlignmentCenter;
    _modeLabel.text = @"MODE: Plain CA (no blur)";
    [self.view addSubview:_modeLabel];

    // Optional Blur x3 overlay (simulates iOS 27 Liquid Glass cost)
    _blurContainer = [[UIView alloc] initWithFrame:CGRectMake(24, 240, W - 48, H - 460)];
    _blurContainer.userInteractionEnabled = NO;
    _blurContainer.hidden = YES;
    for (int i = 0; i < 3; i++) {
        UIVisualEffectView *bv = [[UIVisualEffectView alloc] initWithEffect:[UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemUltraThinMaterialDark]];
        CGFloat inset = i * 28.0;
        bv.frame = CGRectInset(_blurContainer.bounds, inset, inset);
        bv.layer.cornerRadius = 28;
        bv.clipsToBounds = YES;
        [_blurContainer addSubview:bv];
    }
    [self.view addSubview:_blurContainer];

    // Optional Scroll view (simulates Settings / Home icon grid)
    _scrollView = [[UIScrollView alloc] initWithFrame:CGRectMake(16, 225, W - 32, H - 440)];
    _scrollView.hidden = YES;
    _scrollView.backgroundColor = [UIColor clearColor];
    CGFloat tileH = 72;
    for (int i = 0; i < 32; i++) {
        UIView *row = [[UIView alloc] initWithFrame:CGRectMake(0, i * (tileH + 10), W - 32, tileH)];
        row.backgroundColor = [UIColor colorWithHue:(i % 12) / 12.0 saturation:0.65 brightness:0.45 alpha:0.9];
        row.layer.cornerRadius = 14;
        UILabel *lbl = [[UILabel alloc] initWithFrame:CGRectMake(20, 18, W - 72, 36)];
        lbl.textColor = [UIColor whiteColor];
        lbl.font = [UIFont systemFontOfSize:20 weight:UIFontWeightSemibold];
        lbl.text = [NSString stringWithFormat:@"Test Row %02d — Scroll Smoothness", i + 1];
        [row addSubview:lbl];
        [_scrollView addSubview:row];
    }
    _scrollView.contentSize = CGSizeMake(W - 32, 32 * (tileH + 10));
    [self.view addSubview:_scrollView];

    // 60-frame timing histogram
    _histBars = [NSMutableArray arrayWithCapacity:60];
    CGFloat chartY = H - 170;
    CGFloat barW = (W - 32.0) / 60.0;
    for (int i = 0; i < 60; i++) {
        CALayer *bar = [CALayer layer];
        bar.backgroundColor = [UIColor colorWithRed:0.2 green:0.9 blue:0.4 alpha:1.0].CGColor;
        bar.frame = CGRectMake(16 + i * barW, chartY + 60, barW - 1, 2);
        [self.view.layer addSublayer:bar];
        [_histBars addObject:bar];
    }

    // Touch-follow circle
    _touchDot = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 56, 56)];
    _touchDot.backgroundColor = [UIColor colorWithRed:1.0 green:0.25 blue:0.45 alpha:0.85];
    _touchDot.layer.cornerRadius = 28;
    _touchDot.center = CGPointMake(W * 0.5, H * 0.65);
    _touchDot.userInteractionEnabled = NO;
    [self.view addSubview:_touchDot];

    // Mode buttons
    CGFloat bw = (W - 48) / 3.0;
    CGFloat by = H - 88;
    _btnPlain  = [self makeButton:@"Plain CA" frame:CGRectMake(16, by, bw, 48) tag:0];
    _btnBlur   = [self makeButton:@"Blur x3"  frame:CGRectMake(24 + bw, by, bw, 48) tag:1];
    _btnScroll = [self makeButton:@"Scroll"   frame:CGRectMake(32 + 2 * bw, by, bw, 48) tag:2];
    [self.view addSubview:_btnPlain];
    [self.view addSubview:_btnBlur];
    [self.view addSubview:_btnScroll];
    [self updateButtonStyles];

    // CADisplayLink at max supported rate
    _link = [CADisplayLink displayLinkWithTarget:self selector:@selector(tick:)];
    if (@available(iOS 15.0, *)) {
        _link.preferredFrameRateRange = CAFrameRateRangeMake(60, 120, 60);
    }
    [_link addToRunLoop:[NSRunLoop mainRunLoop] forMode:NSRunLoopCommonModes];
    serialLog("[FPSBENCH] started %.0fx%.0f", W, H);
}

- (UIButton *)makeButton:(NSString *)title frame:(CGRect)frame tag:(NSInteger)tag {
    UIButton *b = [UIButton buttonWithType:UIButtonTypeSystem];
    b.frame = frame;
    b.tag = tag;
    b.layer.cornerRadius = 12;
    [b setTitle:title forState:UIControlStateNormal];
    [b setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    b.titleLabel.font = [UIFont systemFontOfSize:16 weight:UIFontWeightBold];
    [b addTarget:self action:@selector(switchMode:) forControlEvents:UIControlEventTouchUpInside];
    return b;
}

- (void)switchMode:(UIButton *)sender {
    _mode = (int)sender.tag;
    _blurContainer.hidden = (_mode != 1);
    _scrollView.hidden = (_mode != 2);
    const char *names[] = {"Plain CA (no blur)", "Blur x3 (Liquid Glass)", "Scroll List"};
    _modeLabel.text = [NSString stringWithFormat:@"MODE: %s", names[_mode]];
    [self updateButtonStyles];
    serialLog("[FPSBENCH] mode=%d %s", _mode, names[_mode]);
}

- (void)updateButtonStyles {
    UIButton *btns[3] = {_btnPlain, _btnBlur, _btnScroll};
    for (int i = 0; i < 3; i++) {
        btns[i].backgroundColor = (i == _mode)
            ? [UIColor colorWithRed:0.15 green:0.55 blue:1.0 alpha:1.0]
            : [UIColor colorWithWhite:0.2 alpha:1.0];
    }
}

- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self moveDot:touches];
}
- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    [self moveDot:touches];
}
- (void)moveDot:(NSSet<UITouch *> *)touches {
    UITouch *t = [touches anyObject];
    if (t) _touchDot.center = [t locationInView:self.view];
}

- (void)tick:(CADisplayLink *)link {
    uint64_t now = nowUs();
    if (!_winStartUs) _winStartUs = now;
    _frameCount++;

    uint64_t dt = _lastTickUs ? (now - _lastTickUs) : 0;
    _lastTickUs = now;
    if (dt > 0 && _winCount < 256) _winDts[_winCount++] = dt;

    // Auto-scroll in mode 2 if user isn't dragging
    if (_mode == 2 && !_scrollView.isDragging && !_scrollView.isDecelerating) {
        CGFloat maxOff = MAX(1.0, _scrollView.contentSize.height - _scrollView.bounds.size.height);
        CGFloat y = fmod((double)_frameCount * 6.0, maxOff * 2.0);
        if (y > maxOff) y = maxOff * 2.0 - y;
        _scrollView.contentOffset = CGPointMake(0, y);
    }

    // Immediate visual motion (disable implicit CA animations!)
    [CATransaction begin];
    [CATransaction setDisableActions:YES];

    CGFloat W = self.view.bounds.size.width;
    CGFloat H = self.view.bounds.size.height;
    _sweepPhase = fmod(_sweepPhase + (dt ? (double)dt / 1000000.0 : 0.0167) * 0.85, 1.0);
    double xNorm = (_sweepPhase < 0.5) ? (_sweepPhase * 2.0) : (2.0 - _sweepPhase * 2.0);
    _sweepBar.position = CGPointMake(12.0 + xNorm * (W - 24.0), 140.0 + (H - 300.0) * 0.5);
    _spinner.transform = CATransform3DMakeRotation((double)_frameCount * 0.08, 0, 0, 1);
    _flash = !_flash;
    _spinner.backgroundColor = _flash
        ? [UIColor colorWithRed:0.15 green:0.65 blue:1.0 alpha:1.0].CGColor
        : [UIColor colorWithRed:1.0 green:0.55 blue:0.1 alpha:1.0].CGColor;

    // Update histogram bar
    double ms = (double)dt / 1000.0;
    _histDts[_histIdx] = ms;
    CGFloat chartBase = H - 110;
    CGFloat barH = MIN(60.0, MAX(2.0, ms * 0.6));
    CALayer *bar = _histBars[_histIdx];
    bar.frame = CGRectMake(bar.frame.origin.x, chartBase - barH, bar.frame.size.width, barH);
    if (ms <= 18.0) bar.backgroundColor = [UIColor colorWithRed:0.15 green:0.95 blue:0.45 alpha:1.0].CGColor;
    else if (ms <= 35.0) bar.backgroundColor = [UIColor colorWithRed:1.0 green:0.8 blue:0.15 alpha:1.0].CGColor;
    else bar.backgroundColor = [UIColor colorWithRed:1.0 green:0.25 blue:0.25 alpha:1.0].CGColor;
    _histIdx = (_histIdx + 1) % 60;

    [CATransaction commit];

    _frameLabel.text = [NSString stringWithFormat:@"#%llu  dt=%.1fms  target=%.1fms",
        (unsigned long long)_frameCount, ms, (link.targetTimestamp - link.timestamp) * 1000.0];

    // 1-second summary to UI + serial console
    uint64_t winUs = now - _winStartUs;
    if (winUs >= 1000000ull && _winCount > 0) {
        double fps = (double)_winCount * 1000000.0 / (double)winUs;
        uint64_t sum = 0, le18 = 0, le35 = 0, le50 = 0, gt50 = 0;
        for (int i = 0; i < _winCount; i++) {
            uint64_t v = _winDts[i];
            sum += v;
            if (v <= 18000) le18++;
            else if (v <= 35000) le35++;
            else if (v <= 50000) le50++;
            else gt50++;
        }
        qsort(_winDts, (size_t)_winCount, sizeof(uint64_t), cmpU64);
        double mean = (double)sum / (double)_winCount / 1000.0;
        double p95 = (double)_winDts[((_winCount - 1) * 95) / 100] / 1000.0;
        double max = (double)_winDts[_winCount - 1] / 1000.0;
        _fpsLabel.text = [NSString stringWithFormat:@"%.1f FPS", fps];
        _statsLabel.text = [NSString stringWithFormat:@"mean=%.1f  p95=%.1f  max=%.1f ms  n=%d", mean, p95, max, _winCount];
        serialLog("[FPSBENCH] mode=%d fps=%.1f mean=%.1fms p95=%.1fms max=%.1fms le18=%llu le35=%llu le50=%llu gt50=%llu n=%d",
            _mode, fps, mean, p95, max,
            (unsigned long long)le18, (unsigned long long)le35,
            (unsigned long long)le50, (unsigned long long)gt50, _winCount);
        _winStartUs = now;
        _winCount = 0;
    }
}

@end

@interface AppDelegate : UIResponder <UIApplicationDelegate>
@property (strong, nonatomic) UIWindow *window;
@end

@implementation AppDelegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)launchOptions {
    serialLog("[FPSBENCH] didFinishLaunching bounds=%.0fx%.0f", [UIScreen mainScreen].bounds.size.width, [UIScreen mainScreen].bounds.size.height);
    self.window = [[UIWindow alloc] initWithFrame:[UIScreen mainScreen].bounds];
    self.window.rootViewController = [[FpsViewController alloc] init];
    [self.window makeKeyAndVisible];
    return YES;
}
@end

static void crashSig(int sig, siginfo_t *info, void *ctx) {
    (void)ctx;
    serialLog("[FPSBENCH] CRASH sig=%d addr=%p", sig, info ? info->si_addr : NULL);
    _exit(128 + sig);
}

static void onException(NSException *ex) {
    serialLog("[FPSBENCH] NSEXC %s: %s", ex.name.UTF8String ?: "?", ex.reason.UTF8String ?: "?");
}

int main(int argc, char *argv[]) {
    @autoreleasepool {
        initSerialLog();
        serialLog("[FPSBENCH] main enter conn=%u", gLogConn);
        NSSetUncaughtExceptionHandler(&onException);
        struct sigaction sa = {0};
        sa.sa_sigaction = crashSig;
        sa.sa_flags = SA_SIGINFO;
        sigaction(SIGSEGV, &sa, NULL);
        sigaction(SIGBUS, &sa, NULL);
        sigaction(SIGABRT, &sa, NULL);
        sigaction(SIGILL, &sa, NULL);
        sigaction(SIGTRAP, &sa, NULL);
        return UIApplicationMain(argc, argv, nil, NSStringFromClass([AppDelegate class]));
    }
}
