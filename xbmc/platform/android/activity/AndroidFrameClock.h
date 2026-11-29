/*
 *  This file is part of Kodi - https://kodi.tv
 *
 *  SPDX-License-Identifier: GPL-2.0-or-later
 *  See LICENSES/README.md for more information.
 */

#pragma once

#include <cstdint>
#include <mutex>

class CAndroidFrameClock
{
public:
  void SetRefreshRate(float hz)
  {
    const int64_t period = (hz >= 1.0f && hz <= 1000.0f)
                               ? static_cast<int64_t>(1000000000.0 / static_cast<double>(hz) + 0.5)
                               : 0;
    std::lock_guard<std::mutex> lock(m_mutex);
    if (m_period != period)
    {
      m_period = period;
      m_frameTime = 0;
    }
  }

  void SetVSyncTime(int64_t frameTime)
  {
    std::lock_guard<std::mutex> lock(m_mutex);
    m_frameTime = frameTime;
  }

  int64_t GetNextFrameTime(int64_t now) const
  {
    const auto frame = GetCurrentFrame(now);
    // MediaCodec's surface path schedules one and a half refresh periods ahead.
    // Zero selects immediate release until a current display sample is available.
    return frame.time + frame.period * 3 / 2;
  }

  float GetLatencyMs(int64_t now) const
  {
    const auto frame = GetCurrentFrame(now);
    return frame.period ? static_cast<float>((now - frame.time) * 0.000001) : 0.0f;
  }

private:
  struct Frame
  {
    int64_t time;
    int64_t period;
  };

  Frame GetCurrentFrame(int64_t now) const
  {
    std::lock_guard<std::mutex> lock(m_mutex);
    if (m_frameTime <= 0 || m_frameTime > now || now - m_frameTime >= m_period)
      return {};
    return {m_frameTime, m_period};
  }

  mutable std::mutex m_mutex;
  int64_t m_frameTime{0};
  int64_t m_period{0};
};
