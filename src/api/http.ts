import { reauthenticateLocalBackend } from '@/helper/local-sign-in'
import { getUrlFromBackend } from '@/helper/utils'
import { activeBackend } from '@/store/setup'
import axios, { AxiosError } from 'axios'

axios.interceptors.request.use((config) => {
  const backend = activeBackend.value

  if (backend) {
    config.baseURL = getUrlFromBackend(backend)
    if (backend.password) config.headers.set('Authorization', `Bearer ${backend.password}`)
    else config.headers.delete('Authorization')
  }
  return config
})

axios.interceptors.response.use(null, async (error: AxiosError) => {
  const backend = activeBackend.value
  const { config } = error
  if (
    error.response?.status === 401 &&
    backend &&
    config?.baseURL === getUrlFromBackend(backend) &&
    config.headers.get('Authorization') === `Bearer ${backend.password}`
  ) {
    await reauthenticateLocalBackend(backend)
  }
  return Promise.reject(error)
})
