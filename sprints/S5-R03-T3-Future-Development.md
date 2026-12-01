### Future Development — Custom Gesture Recognition Improvements

During Sprint 5, we evaluated the custom gesture recognition model under different lighting conditions, hand orientations, and similar finger configurations.

**Live evaluation results (10 trials per scenario):**
- Index-finger pinch: 90% successful activation.
- Middle-finger pinch: 70% unintended activation.
- Ring-finger pinch: 70% unintended activation.
- Relaxed hand: 0% unintended activation.

**Identified limitations:**

The model recognizes the intended index-finger pinch relatively reliably but has difficulty distinguishing it from similar finger configurations, particularly when the hand is angled. Image-level evaluation also revealed reduced recognition performance under certain bright-light conditions with strong shadows.

**Recommended future improvements:**
- Expand training datasets with additional hand orientations, lighting conditions, and user variations.
- Include more negative training samples featuring similar finger configurations.
- Investigate fingertip-landmark distance verification to distinguish index-finger pinches from other pinches.
- Reevaluate confidence thresholds and temporal stability requirements using independent test data.

**Current decision:** Retain the existing model and recognition settings for the final release. These limitations are documented for future optimization rather than introducing unverified changes before the final demonstration.