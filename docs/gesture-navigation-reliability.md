# Gesture Navigation Reliability and Calibration Testing

**Author:** Derrick Mpetsi  
**Project:** SlideKick — Group 4  
**Course:** CPSC 491-05  
**Sprint:** 6  
**Testing Date:** December 10, 2026  
**Tested Commit:** `242962f`  
**Related Tasks:** D1, D2, D5, D6

## 1. Purpose

The purpose of this report is to independently verify inherited gesture-controlled slide navigation, evaluate recognition reliability, and identify potential improvements for the final live demonstration.

## 2. Testing Environment

- Operating system: Windows
- Presentation software: Microsoft PowerPoint
- Python: 3.11.9
- Node.js: 20.20.2
- Camera: Integrated webcam
- Application: SlideKick 0.1.0

## 3. Environment and Regression Verification

The initial development environment presented several compatibility and dependency issues involving Python, Git, Node.js, and Windows symbolic-link permissions.

After troubleshooting and synchronizing the environment with the development baseline, the following results were obtained:

| Verification | Result |
|---|---|
| Python regression tests passed | 647 |
| Unexpected test failures | 0 |
| Skipped tests | 1 |
| Expected failures | 1 |
| Environment validation | 11/11 passed |
| Application startup | Successful |
| Webcam activation | Successful |
| PowerPoint integration | Verified |

## 4. Functional Navigation Verification

Manual end-to-end testing confirmed that SlideKick could recognize hand gestures and control Microsoft PowerPoint.

| Test scenario | Observed result |
|---|---|
| Hand landmark detection | Successful |
| Right swipe recognition | Successful |
| Left swipe recognition | Successful |
| Next slide command | Functional but inconsistent |
| Previous slide command | Functional |
| Gesture recognition feedback | Verified |

Initial testing identified inconsistent forward navigation and occasional incorrect or missed commands.

## 5. Calibration Investigation

The swipe distance threshold was increased from 10% to 15% to evaluate its effect on gesture reliability.

| Calibration setting | Initial | Retest |
|---|---|---|
| Swipe distance | 10% | 15% |
| Slowest allowed swipe | 1.75 seconds | 1.75 seconds |
| Recognition strictness | 55% | 55% |
| Gesture cooldown | 1.5 seconds | 1.5 seconds |

A closed-fist hand repositioning technique was also evaluated to reduce unintended commands while returning the hand to its starting position.

## 6. Comparative Testing Results

| Scenario | Initial success | Retest success |
|---|---|---|
| Right swipe | 3/10 | 8/10 |
| Left swipe | 8/10 | 8/10 |
| Intentional navigation | 11/20 | 16/20 |

The initial negative-trial classifications require clarification and are excluded from direct comparison.

Additional closed-fist repositioning testing produced 6 successful results out of 10 attempts.

The complete calibration retest produced 22 successful results out of 30 attempts (73.3%).

Right-swipe success increased from 30% to 80%, while combined intentional navigation success increased from 55% to 80%.

Because both calibration and hand repositioning technique changed, the improvement cannot be attributed exclusively to the swipe distance adjustment.

## 7. Recommended Demonstration Procedure

1. Launch SlideKick.
2. Verify default gesture-to-command mappings.
3. Configure the tested calibration settings.
4. Start a presentation session.
5. Open PowerPoint in slideshow mode.
6. Ensure the presentation window has focus.
7. Use an open-hand right swipe to advance.
8. Allow the configured cooldown period to finish.
9. Close the hand while repositioning.
10. Reopen the hand and perform the next deliberate gesture.
11. Use a left swipe to return to the previous slide.

## 8. Known Limitations

- Gesture recognition remains inconsistent in some trials.
- Closed-fist repositioning does not eliminate all unintended behavior.
- End-to-end recognition latency has not been independently measured during manual testing.
- Physical two-camera switching has not been verified.
- Additional testing across different users, lighting conditions, hardware, and operating systems remains necessary.
- Full reliability acceptance criteria have not yet been satisfied.

## 9. Conclusion

Independent testing confirmed that inherited gesture-controlled presentation navigation is operational on Windows with Microsoft PowerPoint.

Calibration adjustments and controlled hand repositioning demonstrated measurable improvements in intentional navigation success. However, remaining recognition inconsistencies require additional investigation before claiming full release readiness.

This contribution establishes a reproducible testing baseline, documents observed limitations, and provides practical guidance for the final demonstration.