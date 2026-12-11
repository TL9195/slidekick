
import { useEffect, useRef, useState } from 'react'
import { api } from '../core/api'

type Enrollment = {
  enrollment_id: string
  profile_id: string
  gesture_name: string
  status: string
  target_per_stage: number
  total_samples: number
  stage_counts: Record<string, number>
  progress: {
    collected: number
    target_total: number
    by_stage: Record<string, number>
  }
}

type ErrorResponse = {
  error?: string
}

function GestureEnrollmentSection() {
  const [profileId, setProfileId] = useState('default')
  const [gestureName, setGestureName] = useState('')
  const [enrollment, setEnrollment] = useState<Enrollment | null>(null)
  const [message, setMessage] = useState('')
  const [errorMessage, setErrorMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [cameraOn, setCameraOn] = useState(false)

  const videoRef = useRef<HTMLVideoElement>(null)
  const streamRef = useRef<MediaStream | null>(null)

  useEffect(() => {
    return () => {
      streamRef.current?.getTracks().forEach(track => track.stop())
    }
  }, [])

  async function sendRequest<T>(
    path: string,
    method = 'GET',
    body?: unknown
  ): Promise<T> {
    const result = await api<T & ErrorResponse>(path, method, body)

    if (!result.ok) {
      throw new Error(
        result.body.error || `Request failed: ${result.status}`
      )
    }

    return result.body
  }

  async function runAction(action: () => Promise<void>) {
    setLoading(true)
    setMessage('')
    setErrorMessage('')

    try {
      await action()
    } catch (error) {
      setErrorMessage(
        error instanceof Error
          ? error.message
          : 'An unexpected error occurred.'
      )
    } finally {
      setLoading(false)
    }
  }

  function stopCamera() {
    streamRef.current?.getTracks().forEach(track => track.stop())
    streamRef.current = null

    if (videoRef.current) {
      videoRef.current.srcObject = null
    }

    setCameraOn(false)
  }

  function startCamera() {
    void runAction(async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error('Camera access is not available.')
      }

      stopCamera()

      const stream = await navigator.mediaDevices.getUserMedia({
        video: true,
        audio: false
      })

      streamRef.current = stream

      if (videoRef.current) {
        videoRef.current.srcObject = stream
        await videoRef.current.play()
      }

      setCameraOn(true)
      setMessage('Camera started successfully.')
    })
  }

  function startEnrollment() {
    void runAction(async () => {
      if (!profileId.trim() || !gestureName.trim()) {
        throw new Error(
          'Please enter a profile ID and gesture name.'
        )
      }

      // Generate a short lowercase enrollment ID.
      const newEnrollmentId = `enroll_${Date.now().toString(36)}`

      const data = await sendRequest<Enrollment>(
        '/enrollments',
        'POST',
        {
          profile_id: profileId.trim(),
          enrollment_id: newEnrollmentId,
          gesture_name: gestureName.trim(),
          target_per_stage: 8
        }
      )

      setEnrollment(data)
      setMessage('Enrollment started successfully.')
    })
  }

  function refreshProgress() {
    if (!enrollment) return

    void runAction(async () => {
      const data = await sendRequest<Enrollment>(
        `/enrollments/${encodeURIComponent(enrollment.enrollment_id)}`
      )

      setEnrollment(data)
      setMessage('Enrollment progress updated.')
    })
  }

  function captureSample(stageId: string) {
    if (!enrollment) return

    void runAction(async () => {
      const video = videoRef.current

      if (!video || !cameraOn) {
        throw new Error('Please start the camera first.')
      }

      if (video.videoWidth === 0 || video.videoHeight === 0) {
        throw new Error('Camera is not ready yet.')
      }

      const canvas = document.createElement('canvas')
      canvas.width = video.videoWidth
      canvas.height = video.videoHeight

      const context = canvas.getContext('2d')

      if (!context) {
        throw new Error('Could not capture a camera image.')
      }

      context.drawImage(video, 0, 0)

      const imageBase64 = canvas
        .toDataURL('image/jpeg')
        .split(',')[1]

      await sendRequest(
        `/enrollments/${encodeURIComponent(enrollment.enrollment_id)}/samples`,
        'POST',
        {
          image_base64: imageBase64,
          stage_id: stageId,
          capture_group_id: `group_${crypto.randomUUID().replace(/-/g, '')}`
        }
      )

      const updated = await sendRequest<Enrollment>(
        `/enrollments/${encodeURIComponent(enrollment.enrollment_id)}`
      )

      setEnrollment(updated)
      setMessage(`Sample saved for ${stageId}.`)
    })
  }

  function completeEnrollment() {
    if (!enrollment) return

    void runAction(async () => {
      await sendRequest(
        `/enrollments/${encodeURIComponent(enrollment.enrollment_id)}/complete`,
        'POST',
        {}
      )

      const updated = await sendRequest<Enrollment>(
        `/enrollments/${encodeURIComponent(enrollment.enrollment_id)}`
      )

      setEnrollment(updated)
      stopCamera()
      setMessage('Gesture enrollment completed successfully.')
    })
  }

  function cancelEnrollment() {
    if (!enrollment) return

    void runAction(async () => {
      await sendRequest(
        `/enrollments/${encodeURIComponent(enrollment.enrollment_id)}/cancel`,
        'POST',
        {}
      )

      stopCamera()
      setEnrollment(null)
      setMessage('Gesture enrollment cancelled.')
    })
  }

  const stageOrder = [
  'neutral',
  'slight left tilt',
  'slight right tilt',
  'closer',
  'farther',
  'reposition',
  'reform',
  'final confirmation'
  ]
  const stages = enrollment
  ? stageOrder.map(stage => [
      stage,
      enrollment.stage_counts[stage] ?? 0
    ] as [string, number])
  : []

  const allSamplesCollected = enrollment
    ? enrollment.progress.collected >= enrollment.progress.target_total
    : false

  return (
    <section
      className="calibration-section"
      aria-labelledby="enrollment-heading"
    >
      <h2 id="enrollment-heading">
        Custom Gesture Enrollment
      </h2>

      <p className="calibration-intro">
        Create your own gesture by collecting camera samples
        through guided stages.
      </p>

      {!enrollment ? (
        <div>
          <p>
            <label htmlFor="enrollment-profile">
              Profile ID
            </label>
          </p>

          <input
            id="enrollment-profile"
            type="text"
            value={profileId}
            onChange={event => setProfileId(event.target.value)}
            disabled={loading}
          />

          <p>
            <label htmlFor="enrollment-gesture">
              Gesture name
            </label>
          </p>

          <input
            id="enrollment-gesture"
            type="text"
            value={gestureName}
            placeholder="Example: open_hand"
            onChange={event => setGestureName(event.target.value)}
            disabled={loading}
          />

          <p>
            <button
              type="button"
              onClick={startEnrollment}
              disabled={loading}
            >
              Start enrollment
            </button>
          </p>
        </div>
      ) : (
        <div>
          <p>
            <strong>Profile:</strong> {enrollment.profile_id}
          </p>

          <p>
            <strong>Gesture:</strong> {enrollment.gesture_name}
          </p>

          <p>
            <strong>Status:</strong> {enrollment.status}
          </p>

          <p>
            <strong>Samples collected:</strong>{' '}
            {enrollment.progress.collected} /{' '}
            {enrollment.progress.target_total}
          </p>

          <progress
            value={enrollment.progress.collected}
            max={enrollment.progress.target_total || 1}
            aria-label="Gesture enrollment progress"
          />

          {enrollment.status === 'in_progress' && (
            <>
              <h3>Camera preview</h3>

              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                aria-label="Gesture enrollment camera"
                style={{
                  width: '100%',
                  maxWidth: '420px',
                  borderRadius: '8px'
                }}
              />

              <p>
                {cameraOn ? (
                  <button
                    type="button"
                    onClick={stopCamera}
                  >
                    Stop camera
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={startCamera}
                    disabled={loading}
                  >
                    Start camera
                  </button>
                )}
              </p>

              <h3>Guided sample collection</h3>

              <p>
                Follow each stage and capture enough samples
                to reach the required target.
              </p>

              {stages.map(([stageId, count]) => (
                <div key={stageId}>
                  <p>
                    <strong>{stageId}</strong>
                    {' — '}
                    {count} / {enrollment.target_per_stage}
                  </p>

                  <progress
                    value={count}
                    max={enrollment.target_per_stage}
                    aria-label={`${stageId} progress`}
                  />

                  <p>
                    <button
                      type="button"
                      disabled={
                        loading ||
                        !cameraOn ||
                        count >= enrollment.target_per_stage
                      }
                      onClick={() => captureSample(stageId)}
                    >
                      Capture sample
                    </button>
                  </p>
                </div>
              ))}

              <p>
                <button
                  type="button"
                  onClick={refreshProgress}
                  disabled={loading}
                >
                  Refresh progress
                </button>
              </p>

              <p>
                <button
                  type="button"
                  onClick={completeEnrollment}
                  disabled={loading || !allSamplesCollected}
                >
                  Complete enrollment
                </button>
              </p>

              <p>
                <button
                  type="button"
                  onClick={cancelEnrollment}
                  disabled={loading}
                >
                  Cancel enrollment
                </button>
              </p>
            </>
          )}

          {enrollment.status === 'completed' && (
            <p>
              Enrollment has been completed.
              The gesture is ready for the next training step.
            </p>
          )}
        </div>
      )}

      {message && <p role="status">{message}</p>}

      {errorMessage && <p role="alert">{errorMessage}</p>}
    </section>
  )
}

export default GestureEnrollmentSection
