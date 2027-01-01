# HALs

**Situação em 2026-12-31**: nenhum HAL foi provado no aparelho, e nenhum saiu de uma build da ROM. O que existe é código lido, política compilada e seis partes testadas no computador. Nenhum HAL daqui é da CLO.

Os dados ficam em [research/hals.json](../research/hals.json). A mesma lista gera as tabelas abaixo, é comparada com o produto avaliado e confere a build.

## Os cinco estados

| Estado | O que prova | Como conferir |
| --- | --- | --- |
| Fonte disponível | O código está no manifesto, em um commit fixo | `tools/check_hals.py` |
| Módulo compilado | O arquivo existe na saída da build e está em `module-info.json` | `tools/check_hals.py --out` |
| Módulo empacotado | O arquivo está na lista de uma imagem | `tools/check_hals.py --out` |
| Serviço ativo | O init o mantém rodando e a interface está registrada | `tools/check_hals.py --logs` |
| Função comprovada | O teste da tabela passou no aparelho | Só uma pessoa com o telefone |

Hoje todas as linhas estão no primeiro. `tools/build_rom.sh` roda a segunda e a terceira conferência sozinho. Para a quarta, use uma coleta:

```bash
tools/check_hals.py --logs ~/coleta-r8q
```

A própria build ainda confere o que esta ferramenta não repete: a compatibilidade VINTF da imagem final, as bibliotecas que cada binário pede (`check_elf_file`) e os rótulos dentro de cada APEX. Se uma delas falhar, a build para.

## A matriz

`v4` é a versão que o HAL declara. A faixa é a que o Android 17 aceita na matriz 202604. Todas as declarações ativas cabem nela, e nenhuma instância tem dois donos. Todos os binários são arm64: o produto não tem parte de 32 bits. Nenhum HAL usa HIDL, porque a matriz não aceita mais: `lshal` não deve mostrar nenhum serviço do aparelho.

### Quem faz cada função

| HAL | Interface AIDL | Faixa na matriz | Implementação | Origem | Licença | Candidata | Decisão |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Composição da tela | graphics.composer3 v4: `IComposer/default` | 4-5 | drm_hwcomposer com HWC3 em AIDL | `external/drm_hwcomposer-upstream`<br>9a91f7aedb55 | Apache-2.0 | HAL de tela da CLO | Manter. A CLO pede composer HIDL e o driver sde |
| Memória gráfica | graphics.allocator v3: `IAllocator/default` | 1-3 | minigbm com alocador AIDL | `external/minigbm-upstream`<br>1d9b420627dc | BSD-3-Clause | gralloc da CLO | Manter. O da CLO pede ION e KGSL |
| EGL, GLES e Vulkan | nenhuma | não se aplica | Mesa 26.2.3, freedreno e turnip | `external/mesa`<br>f3ac9f68abcf | MIT | external/mesa3d do AOSP; driver Adreno fechado | Manter. O da AOSP não tem as correções do port, e o fechado pede KGSL |
| Áudio | audio.core v4: `IConfig/default`, `IModule/default`, `IModule/r_submix`, `IModule/bluetooth`<br>bluetooth.audio v6: `IBluetoothAudioProviderFactory/default`<br>vendor.mainline.audio v2: `IControl/default` | 1-4 e 3-6 | HAL ALSA com perfil UCM | `hardware/mainline/samsung-common`<br>d8311c5502f6 | Apache-2.0 | HAL de áudio da CLO | Manter. O da CLO pede calibração ACDB fechada |
| Efeitos de áudio | audio.effect v4: `IFactory/default` | 1-4 | Ponte para os efeitos de software do AOSP | `hardware/mainline/common`<br>2aa088a4f4bc | Apache-2.0 | Efeitos dentro do APEX de áudio (internal_effects) | Manter |
| Câmera | camera.provider v4: `ICameraProvider/internal/0` | 1-4 | CAMSS com ISP na GPU; lentes IMX555, HI847, S5K3L6 e IMX616 | `hardware/mainline/samsung-common`<br>d8311c5502f6 | Apache-2.0 | CamX, da Samsung e da Qualcomm | Manter. O CamX é fechado e pede o driver cam_req_mgr |
| Codecs de vídeo | media.c2 v1: `IComponentStore/default` | 1-2 | v4l2_codec2 sobre o driver iris | `external/v4l2_codec2`<br>6685af1c6546 | BSD-3-Clause | HAL de mídia da CLO (OMX) | Manter. OMX saiu da matriz. Vídeo de 10 bits fica com o decodificador de software |
| Energia | power v7: `IPower/default` | 5-7 | HAL do AOSP, que só responde o que não sabe fazer | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | libperfmgr, no grupo power-hints; HAL de desempenho da CLO | Manter. O grupo fica opcional até haver ganho medido. O da CLO pede o perfd fechado |
| Medição de energia | nenhuma | não se aplica | nenhuma: o port não tem quem meça | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | Serviço de exemplo do AOSP | Não instalar. O de exemplo sorteia os números, e o Android acredita |
| Temperatura | thermal v3: `IThermal/default` | 3 | libpm com thermal-sm8250.json | `hardware/linaro/libpm`<br>af3a33c2dd59 | LGPL-2.1-or-later | HAL do Pixel (hardware/google/pixel/thermal) | Manter. É o único dono dos limites |
| Bateria | health v5: `IHealth/default` | 3-5 | HAL do AOSP, que lê o kernel | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | nenhuma avaliada | Manter |
| Carga limitada | vendor.lineage.health v2: `IChargingControl/default`, `IFastCharge/default` | fora da matriz: é do LineageOS | HAL do LineageOS com o desvio do MAX77705 | `hardware/lineage/interfaces`<br>de5b62a4dca3 | Apache-2.0 e BSD-3-Clause-Clear | nenhuma avaliada | Manter |
| Carga reversa | vendor.lineage.powershare v1: `IPowerShare/default` | fora da matriz: é do LineageOS | HAL do LineageOS com o P9320 | `hardware/lineage/interfaces`<br>de5b62a4dca3 | Apache-2.0 e BSD-3-Clause-Clear | nenhuma avaliada | Manter. O autor diz que carga sem fio não foi testada |
| Suspensão | android.system.suspend v1: `ISystemSuspend/default` | do sistema | Serviço do AOSP | `system/hardware/interfaces`<br>android-17.0.0_r1 | Apache-2.0 | nenhuma | Manter |
| Alarme com o telefone desligado | nenhuma | não se aplica | Serviço do port, sem interface binder | `hardware/mainline/qcom`<br>330c45d11d33 | Apache-2.0 e BSD-3-Clause | nenhuma avaliada | Manter |
| Rádio | radio.config v3: `IRadioConfig/default`<br>radio.data v3: `IRadioData/slot1`, `IRadioData/slot2`<br>radio.messaging v3: `IRadioMessaging/slot1`, `IRadioMessaging/slot2`<br>radio.modem v3: `IRadioModem/slot1`, `IRadioModem/slot2`<br>radio.network v3: `IRadioNetwork/slot1`, `IRadioNetwork/slot2`<br>radio.sim v3: `IRadioSim/slot1`, `IRadioSim/slot2`<br>radio.voice v3: `IRadioVoice/slot1`, `IRadioVoice/slot2` | 3-5 | mm-radio e ModemManager, com o sdx55_sahara do r8q | `hardware/mainline/mm-radio`<br>a687e89d60dd | GPL-3.0-only | rild da Samsung | Manter. O da Samsung é fechado e não foi avaliado |
| Wi-Fi | wifi.supplicant v5: `ISupplicant/default`<br>wifi.hostapd v3: `IHostapd/default` | 4-5 e 2-3 | Sem IWifi: o framework usa o wpa_supplicant e o hostapd | `external/wpa_supplicant_8`<br>4d70ee052a9f | BSD-3-Clause | HAL do port (com.android.hardware.wifi.mainline); qcwcn da CLO | Manter sem HAL até o do port ser testado no aparelho. O da CLO pede comandos que o ath11k não tem |
| Bluetooth | bluetooth v1: `IBluetoothHci/default` | 1 | HAL do AOSP sobre o Bluetooth do kernel | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | nenhuma avaliada | Manter |
| NFC | nfc v2: `INfc/default` | 1-2 | HAL do r8q para os dois controladores | `device/samsung/r8q`<br>2f296a475d85 | Apache-2.0 | nenhuma avaliada | Manter |
| GNSS | gnss v7: `IGnss/default` | 2-7 | HAL do r8q por QMI | `device/samsung/r8q`<br>2f296a475d85 | Apache-2.0 | nenhuma avaliada | Manter |
| USB | usb v4: `IUsb/default` | 1-4 | HAL básico do LineageOS, mais o bloqueio do r8q | `hardware/lineage/interfaces`<br>de5b62a4dca3 | Apache-2.0 e BSD-3-Clause-Clear | HAL USB da CLO | Manter. O da CLO pede nós do msm-dwc3 |
| Sensores | sensors v3: `ISensors/default`<br>vendor.mainline.sensors v1: `IVirtualSensors/default` | 2-3 | HAL do port, com libssc para o SLPI | `hardware/mainline/common`<br>2aa088a4f4bc | Apache-2.0 | nenhuma avaliada | Manter |
| Vibração | vibrator v4: `IVibrator/default`, `IVibratorManager/default` | 1-4 | HAL do port sobre FF_RUMBLE | `hardware/mainline/samsung-common`<br>d8311c5502f6 | Apache-2.0 | HAL de vibração da CLO | Manter. O da CLO pede efeitos que o driver não oferece |
| Luzes | light v2: `ILights/default` | 2-3 | HAL do LineageOS | `hardware/lineage/interfaces`<br>de5b62a4dca3 | Apache-2.0 e BSD-3-Clause-Clear | nenhuma avaliada | Manter |
| Digital | biometrics.fingerprint v4: `IFingerprint/default` | 3-5 | Serviço do r8q sobre a biblioteca da Samsung | `device/samsung/r8q`<br>2f296a475d85 | Apache-2.0 | nenhuma: o leitor só tem driver fechado | Manter, com a contagem por usuário |
| Digital virtual | biometrics.fingerprint.virtualhal v1: `IVirtualHal/virtual` | do sistema | Leitor de mentira que todo produto AOSP leva para testes | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | nenhuma | Deixar. O Android só o usa com ro.debuggable=1, que o crDroid nunca grava |
| Senha da tela (Gatekeeper) | gatekeeper v1: `IGatekeeper/default`<br>security.sharedsecret v1: `ISharedSecret/gatekeeper` | 1 | Software do AOSP | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | gatekeeper.mdfpp, da Samsung | Manter e avisar: não há proteção por hardware |
| Chaves (KeyMint) | security.keymint v5: `IKeyMintDevice/default`<br>security.keymint v3: `IRemotelyProvisionedComponent/default`<br>security.secureclock v1: `ISecureClock/default`<br>security.sharedsecret v1: `ISharedSecret/default` | 1-5, 1-3, 1 e 1 | Software do AOSP | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | Keymaster da Samsung, no TrustZone | Manter e avisar: as chaves não ficam no TrustZone |
| Memória por processo | memtrack v1: `IMemtrack/default` | 1 | Exemplo do AOSP, que diz não saber | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | nenhuma avaliada | Manter. Ele recusa a pergunta, não inventa |
| CAS | cas v1: `IMediaCasService/default` | 1 | Exemplo do AOSP | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | nenhuma | Manter |
| DRM ClearKey | drm v2: `IDrmFactory/clearkey` | 1-2 | ClearKey do AOSP | `frameworks/av`<br>99af06f1d165 | Apache-2.0 | Widevine da Samsung | Manter. O Widevine é fechado, e serviços pagos podem ficar em baixa resolução ou recusar |
| Troca de partição (boot control) | nenhuma | não se aplica | nenhuma | `hardware/interfaces`<br>a10a565d478b | Apache-2.0 | nenhuma | Não instalar. O aparelho não tem partições A/B |

### Do que cada um depende

| HAL | Serviço do init | Arquivo | Usuário | SELinux | Bibliotecas | Nós e kernel |
| --- | --- | --- | --- | --- | --- | --- |
| Composição da tela | `vendor.hwcomposer-3.drm_upstream` | `/apex/com.android.hardware.graphics.composer/bin/hw/android.hardware.composer.hwc3-service.drm_upstream` | system | `hal_graphics_composer_default_exec` | libdrm, libsync, libui | /dev/dri/card*, /sys/class/backlight; atomic modesetting do msm |
| Memória gráfica | `vendor.graphics.allocator.minigbm_upstream` | `/apex/com.android.hardware.graphics.allocator/bin/hw/android.hardware.graphics.allocator-service.minigbm_upstream` | system | `hal_graphics_allocator_default_exec` | libminigbm_gralloc_upstream, libdmabufheap, libdrm, libgralloctypes; mapper.minigbm_upstream.so (mapper 5, em C) no processo de quem usa | /dev/dma_heap/system, /dev/dri/renderD*; modificadores UBWC do msm |
| EGL, GLES e Vulkan | nenhum | `/vendor/lib64/{libgallium_dri.so,egl/libEGL_mesa.so,hw/vulkan.freedreno.so}` | nenhum | `same_process_hal_file` | libdrm, libnativewindow, libsync, libz | /dev/dri/renderD128; firmware a650_sqe, a650_gmu e a650_zap |
| Áudio | `vendor.audio-hal-aidl` | `/apex/com.android.hardware.audio/bin/hw/android.hardware.audio.service-aidl.mainline` | audioserver | `hal_audio_default_exec` | libasound, libmedia_helper, libbluetooth_audio_session_aidl, android.hardware.bluetooth.audio-impl | /dev/snd/pcmC*, /dev/snd/controlC*, /proc/asound; QDSP6, SLIMbus, Q6Voice e CS35L41 no kernel |
| Efeitos de áudio | `vendor.audio-effect-hal-aidl` | `/vendor/bin/hw/android.hardware.audio.effect.service-aidl.legacy` | audioserver | `hal_audio_default_exec` | libeffectconfig, libaudio_aidl_conversion_effect_ndk, libmedia_helper | nenhum |
| Câmera | `vendor.camera.provider-mainline` | `/apex/com.android.hardware.camera.provider/bin/hw/android.hardware.camera.provider-service.mainline` | cameraserver | `hal_camera_default_exec` | libcamera_metadata, libexif, libjpeg, libyuv, libsync | /dev/media0, /dev/video*, /dev/v4l-subdev* do CAMSS; devfreq 3d00000.gpu |
| Codecs de vídeo | `android-hardware-media-c2-v4l2-hal` | `/vendor/bin/hw/android.hardware.media.c2-service-v4l2` | media | `mediacodec_exec` | libv4l2_codec2_v4l2; filtro seccomp próprio | /dev/video* do iris; firmware vpu-1.0 |
| Energia | `vendor.power-default` | `/vendor/bin/hw/android.hardware.power-service.example` | nobody | `hal_power_default_exec` | libbinder_ndk, libfmq | nenhum |
| Medição de energia | nenhum | nenhum | nenhum | nenhum | nenhuma | nenhum |
| Temperatura | `vendor.hal_thermal` | `/vendor/bin/hw/android.hardware.thermal-service.linaro-generic` | system | `hal_thermal_linaro_exec` | libpm_libthermal, libjsoncpp | /sys/class/thermal, /sys/class/devfreq e netlink genérico; TSENS |
| Bateria | `vendor.health-default` | `/vendor/bin/hw/android.hardware.health-service.example` | system | `hal_health_default_exec` | libhealthloop, libbatterymonitor | /sys/class/power_supply/* |
| Carga limitada | `vendor.lineage_health` | `/vendor/bin/hw/vendor.lineage.health-service.default` | system | `hal_lineage_health_default_exec` | libbase, libbinder_ndk | /sys/class/power_supply/max77705-charger/device/bypass_charging |
| Carga reversa | `vendor.powershare-default` | `/vendor/bin/hw/vendor.lineage.powershare-service.default` | system | `hal_lineage_powershare_default_exec` | libbase, libbinder_ndk | /sys/class/power_supply/wireless/tx_enable |
| Suspensão | `system_suspend` | `/system/bin/hw/android.system.suspend-service` | system | `system_suspend_exec` | libbase, libbinder_ndk | /sys/power/state, /sys/power/wakeup_count, /sys/class/wakeup |
| Alarme com o telefone desligado | `vendor.poweroffalarm` | `/apex/org.mainline.qcom.poweroffalarm/bin/poweroffalarm` | system | `poweroffalarm_exec` | libbase, libcutils | /dev/rtc0, /data/vendor/qcom_poweroffalarm/alarm_ms |
| Rádio | `vendor.radio-hal` | `/vendor/bin/hw/android.hardware.mm-radio-service` | root | `rild_exec` | binário em Rust; D-Bus até o ModemManager | /dev/wwan0*, QRTR; SDX55M por PCIe e MHI |
| Wi-Fi | `wpa_supplicant` | `/apex/com.android.hardware.wpa_supplicant/bin/hw/wpa_supplicant` | wifi | `hal_wifi_supplicant_default_exec` | libnl, libcrypto, libssl | nl80211; ath11k (QCA6390) e wlan0 |
| Bluetooth | `vendor.bluetooth-default` | `/vendor/bin/hw/android.hardware.bluetooth-service.default` | bluetooth | `hal_bluetooth_default_exec` | libbase, libbinder_ndk | soquete HCI do kernel, /dev/rfkill; btqca |
| NFC | `vendor.nfc_hal_service` | `/vendor/bin/hw/android.hardware.nfc-service.s3fwrn5` | nfc | `hal_nfc_default_exec` | libbase, libbinder_ndk | /dev/nxp-nci ou /dev/s3fwrn5-nci, conforme a placa |
| GNSS | `vendor.gnss-qmi` | `/vendor/bin/hw/android.hardware.gnss-service.qmi` | gps | `hal_gnss_default_exec` | libqmi-glib, libqrtr-glib, libglib-2.0, libgio-2.0, libgobject-2.0 | /dev/wwan0qmi0 |
| USB | `vendor.usb-default` | `/vendor/bin/hw/android.hardware.usb-service.basic` | root | `hal_usb_default_exec` | libbase, libbinder_ndk | /sys/module/usbcore/parameters/authorized_default |
| Sensores | `vendor.sensors-mainline` | `/apex/com.android.hardware.sensors/bin/hw/android.hardware.sensors-service.mainline` | system | `hal_sensors_default_exec` | libsensors_iio, libsensors_input, libssc, libfmq | SLPI por QRTR e FastRPC, /sys/bus/iio/devices, /dev/input |
| Vibração | `vendor.vibrator-mainline` | `/apex/com.android.hardware.vibrator/bin/hw/android.hardware.vibrator-service.mainline` | system | `hal_vibrator_default_exec` | libbase, libbinder_ndk | /dev/input/event* com force feedback |
| Luzes | `vendor.light-default` | `/vendor/bin/hw/android.hardware.light-service.lineage` | system | `hal_light_default_exec` | libbase, libbinder_ndk | /sys/class/backlight/*, /sys/class/leds/* |
| Digital | `vendor.fingerprint-default` | `/vendor/bin/hw/android.hardware.biometrics.fingerprint-service.samsung` | system | `hal_fingerprint_default_exec` | libcrypto; abre libbauthserver.so e gatekeeper.mdfpp.so, fechadas | QSEECom, /dev/dma_heap/default_cma_region, local_hbm_mode do painel |
| Digital virtual | `fingerprint-virtual` | `/apex/com.android.hardware.biometrics.fingerprint.virtual/bin/hw/android.hardware.biometrics.fingerprint-service.example` | nobody | `hal_fingerprint_default_exec` | libbinder_ndk | nenhum |
| Senha da tela (Gatekeeper) | `vendor.gatekeeper_nonsecure` | `/apex/com.android.hardware.gatekeeper/bin/hw/android.hardware.gatekeeper-service.nonsecure` | system | `hal_gatekeeper_default_exec` | libcrypto, libgatekeeper, libkeymaster_portable | nenhum |
| Chaves (KeyMint) | `vendor.keymint-default` | `/apex/com.android.hardware.keymint/bin/hw/android.hardware.security.keymint-service.nonsecure` | nobody | `hal_keymint_default_exec` | binário em Rust | nenhum |
| Memória por processo | `vendor.memtrack-default` | `/apex/com.android.hardware.memtrack/bin/hw/android.hardware.memtrack-service.example` | nobody | `hal_memtrack_default_exec` | libbinder_ndk | nenhum |
| CAS | `vendor.cas-default` | `/apex/com.android.hardware.cas/bin/hw/android.hardware.cas-service.example` | media | `hal_cas_default_exec` | libbinder_ndk, plug-ins de TV | nenhum |
| DRM ClearKey | `vendor.drm-clearkey-service` | `/apex/com.android.hardware.drm.clearkey/bin/hw/android.hardware.drm-service.clearkey` | media | `hal_drm_clearkey_aidl_exec` | libcrypto, libprotobuf | nenhum |
| Troca de partição (boot control) | nenhum | nenhum | nenhum | nenhum | nenhuma | nenhum |

### Como provar

| HAL | Prova até agora | Teste no aparelho | Desempenho | VTS |
| --- | --- | --- | --- | --- |
| Composição da tela | verificado no código | Imagem, brilho e retomada em 60 e 120 Hz, com overlay ligado e desligado nas opções do desenvolvedor | dumpsys SurfaceFlinger: composição pelo DPU ou pela GPU, e quadros perdidos | `VtsHalGraphicsComposer3_TargetTest` |
| Memória gráfica | verificado no código | Câmera, vídeo e jogos na tela ao mesmo tempo, sem listras nem cor errada | dumpsys gfxinfo e memória de DMA-BUF em /sys/kernel/dmabuf | `VtsHalGraphicsAllocatorAidl_TargetTest` |
| EGL, GLES e Vulkan | testado no host: cache de shaders (tests/shader_cache) | dumpsys SurfaceFlinger \| grep GLES deve citar FD650. SwiftShader ou llvmpipe é defeito | Tempo de quadro pelo Perfetto em 60 e 120 Hz, e fds_total do cache de shaders | nenhum |
| Áudio | verificado no código | Alto-falante, fone, cada microfone, gravação, ligação nos dois sentidos, USB e Bluetooth | dumpsys media.audio_flinger: underruns com a tela apagada e ao trocar de saída | `VtsHalAudioCoreTargetTest`<br>`VtsHalBluetoothAudioTargetTest` |
| Efeitos de áudio | verificado no código | Equalizador e volume por aplicativo; dumpsys media.audio_flinger lista os efeitos | Uso de CPU do serviço com música e tela apagada | `VtsHalAudioEffectFactoryTargetTest`<br>`VtsHalAudioEffectTargetTest` |
| Câmera | verificado no código | Foto e vídeo em cada lente, flash, foco, e de novo depois de suspender | Tempo por quadro no Perfetto e temperatura em dez minutos de gravação | `VtsAidlHalCameraProvider_TargetTest` |
| Codecs de vídeo | verificado no código | H.264, HEVC e VP9 em 60 fps, pular no vídeo, girar a tela, gravar H.264 e conferir a sincronia | Quadros perdidos em dumpsys media.metrics e CPU do serviço | `VtsHalMediaC2V1_0TargetVideoDecTest`<br>`VtsHalMediaC2V1_0TargetVideoEncTest` |
| Energia | testado no host: tests/power_hal e tests/power_hints | dumpsys android.hardware.power.IPower/default sem modo declarado | Tempo de abertura e quadros perdidos com tools/measure.py, com e sem o grupo | `VtsHalPowerTargetTest` |
| Medição de energia | verificado no código | service list não mostra android.hardware.power.stats | Não se aplica | nenhum |
| Temperatura | verificado no código | dumpsys thermalservice com valores plausíveis e aviso ao passar do limite, sem forçar temperatura | Curva de temperatura e frequência em 30 minutos de carga | `VtsHalThermalTargetTest` |
| Bateria | verificado no código | dumpsys battery igual ao sysfs, com o telefone na tomada, no computador e desligado | Consumo parado em oito horas | `VtsHalHealthTargetTest` |
| Carga limitada | verificado no código | Limitar a 80 % e ver a corrente cair a zero sem a bateria descer | Não se aplica | nenhum |
| Carga reversa | verificado no código | Ligar com outro aparelho nas costas e conferir a temperatura | Não se aplica | nenhum |
| Suspensão | verificado no código | 50 ciclos de suspensão, com alarme, Wi-Fi e modem depois de cada um | dumpsys suspend_control_internal e system_sleep_stats | nenhum |
| Alarme com o telefone desligado | verificado no código | Marcar um alarme, desligar e ver o telefone acordar para ele | Não se aplica | nenhum |
| Rádio | testado no host: cópias da EFS e log sem IMEI (tests/sahara) | SMS, ligação com áudio nos dois sentidos, VoLTE, os dois chips e modo avião. Nunca ligue para emergência como teste | Consumo parado com e sem chip, e dados em download | `VtsHalRadioTargetTest` |
| Wi-Fi | testado no host: aviso de interface perdida (tests/wifi) | Conectar, ligar e desligar o hotspot, Wi-Fi Direct, e voltar da suspensão conectado | Vazão e consumo com a tela apagada | `VtsHalWifiSupplicantStaIfaceTargetTest`<br>`VtsHalWifiSupplicantP2pIfaceTargetTest`<br>`VtsHalHostapdTargetTest` |
| Bluetooth | verificado no código | Parear, música, ligação por fone, e religar depois do modo avião | Falhas de áudio com Wi-Fi em uso | `VtsHalBluetoothTargetTest` |
| NFC | verificado no código | Ler uma etiqueta e pagar por aproximação só se o aplicativo aceitar a ROM | Consumo parado com NFC ligado | `VtsAidlHalNfcTargetTest` |
| GNSS | verificado no código | Posição a céu aberto, primeira fixação e de novo depois de suspender | Tempo até a primeira posição | `VtsHalGnssTargetTest` |
| USB | testado no host (QEMU): bloqueio de dispositivos | Transferir arquivo, pendrive, fone, e o bloqueio de USB com a tela travada | Não se aplica | `VtsAidlUsbTargetTest` |
| Sensores | verificado no código | Girar a tela, aproximar o ouvido na ligação, brilho automático e retomada | Consumo do SLPI com a tela apagada | `VtsAidlHalSensorsTargetTest` |
| Vibração | verificado no código | Tocar no teclado e receber ligação | Atraso entre o toque e a vibração | `VtsHalVibratorTargetTest`<br>`VtsHalVibratorManagerTargetTest` |
| Luzes | verificado no código | Brilho manual e automático, no mínimo e no máximo | Não se aplica | `VtsHalLightTargetTest` |
| Digital | testado no host: tests/fingerprint | Cadastrar, recusar outro dedo, cancelar, bloquear em 5 e 20 erros, e reiniciar | Tempo entre o toque e o desbloqueio | `VtsHalBiometricsFingerprintTargetTest` |
| Digital virtual | verificado no código | init.svc.fingerprint-virtual nunca aparece rodando | Não se aplica | nenhum |
| Senha da tela (Gatekeeper) | verificado no código | Errar a senha várias vezes: a espera precisa crescer, também depois de reiniciar | Não se aplica | `VtsHalGatekeeperTargetTest`<br>`VtsAidlSharedSecretTargetTest` |
| Chaves (KeyMint) | verificado no código | Criar e usar uma chave, reiniciar e usar de novo | Não se aplica | `VtsAidlKeyMintTargetTest`<br>`VtsAidlSecureClockTargetTest` |
| Memória por processo | verificado no código | dumpsys meminfo funciona e mostra GPU como zero | Não se aplica | `VtsHalMemtrackTargetTest` |
| CAS | verificado no código | Só importa para TV | Não se aplica | `VtsHalCasAidlTargetTest` |
| DRM ClearKey | verificado no código | Vídeo de teste com ClearKey | Não se aplica | `VtsAidlHalDrmTargetTest` |
| Troca de partição (boot control) | verificado no código | Não se aplica | Não se aplica | nenhum |
## O que a leitura achou e a série corrige

| Defeito | Correção | Prova |
| --- | --- | --- |
| Depois do hotspot, o Wi-Fi ficava ligado e sem rede | `packages/modules/Wifi` 0001 | testado no host |
| O Wi-Fi Direct procurava uma interface que nada cria | `device/samsung/r8q` 0018 | verificado no código |
| O consumo do modem e da GPU era sorteado | `device/mainline/common` 0002 | verificado no código |
| A tela de bateria usava um perfil genérico, com bateria de 2 mAh | `device/samsung/r8q` 0019 | testado no host |
| Trocar de usuário zerava os erros da digital | `device/samsung/r8q` 0015 a 0017 | testado no host |
| O HAL de energia dizia aceitar modos que não faz | `hardware/interfaces` 0002 | testado no host |
| O bloqueio de USB gravava em um arquivo que o 7.4 não tem | `device/samsung/r8q` 0008 | testado no host (QEMU) |
| O alto-falante tocava sem o firmware que o protege | `device/samsung/r8q` 0013 | verificado no código |
| A tela dependia de `/dev/dri/card1` | `device/samsung/r8q` 0011 | verificado no código |
| Uma cópia ruim da EFS do modem podia apagar a boa | `device/samsung/r8q` 0009 | testado no host |

## Suítes VTS

Nenhuma rodou. Os nomes da última coluna vêm dos `Android.bp` nos commits do manifesto congelado. Elas saem da mesma árvore da ROM, com o telefone ligado e root:

```bash
atest VtsHalThermalTargetTest
```

Comece por energia, temperatura, bateria e luzes, que não mexem em dado nenhum. **As de digital, Gatekeeper e KeyMint criam e apagam cadastros e chaves.** Rode-as só em um aparelho sem senha e sem nada que você queira guardar. A de vídeo é escrita para o HAL antigo e pode precisar de ajuste.

Falhas esperadas, por escolha: `hasFixedPerformance` em `VtsHalPowerTargetTest`, porque o HAL diz que não tem esse modo.

## Um dono por recurso

Dois serviços no mesmo nó desfazem o trabalho um do outro. Hoje a divisão é esta:

| Recurso | Dono |
| --- | --- |
| Frequência máxima da CPU e da GPU | HAL de temperatura, pelos dispositivos de resfriamento |
| Frequência mínima da GPU | HAL de câmera, só enquanto a câmera usa a GPU |
| `cpu.uclamp.min` do aplicativo em uso | HAL de energia, só com o grupo `power-hints` |
| Frequência da CPU | Governador `schedutil`, sem ninguém por cima |
| Corrente de carga | Kernel, pela temperatura da bateria. O HAL do LineageOS só liga e desliga o desvio |
| Brilho | HAL de composição. O de luzes só entra se ele não anunciar brilho |

O limite de temperatura sempre vence: nenhum outro dono escreve na frequência máxima.

## Trilha da CLO

A árvore do LineageOS para o SM8250 parou nas tags abaixo. O servidor da CLO está bloqueado neste ambiente, então não sei se há tag mais nova.

| Componente | Commit do LineageOS | Última tag da CLO |
| --- | --- | --- |
| Áudio | `85c649d99478` | LA.UM.9.12.1.r1-09700-SMxx50.QSSI12.0, 2024-10-10 |
| Tela | `1062b67b900e` | LA.UM.9.12.r1-18400-SMxx50.QSSI14.0, 2025-10-31 |
| Mídia | `de3a6cfed865` | LA.UM.9.12.1.r1-09700-SMxx50.QSSI12.0, 2024-10-10 |

Comparei cada HAL com as interfaces do Linux 7.4. Nenhum funciona inteiro, e o que falta não é um detalhe:

| HAL da CLO | O que falta no 7.4 | Custo de um adaptador | Decisão |
| --- | --- | --- | --- |
| Tela | 136 das 173 propriedades DRM do `sde`, 181 de 204 símbolos de header, ION, sete bibliotecas fechadas. A interface é HIDL 2.1 a 2.4 | Reescrever o HAL | Rejeitado |
| Mídia | 189 de 263 símbolos V4L2 e do Venus antigo. Usa `/dev/video32`, `/dev/video33` e `/dev/ion` fixos. A interface é OMX | Reescrever o HAL | Rejeitado |
| Áudio | `linux/msm_audio_calibration.h` e os 19 controles de mixer que ele procura. Pede `libacdbloader.so`, fechada | Um driver de calibração e um substituto para a biblioteca | Rejeitado |
| Energia | Configuração do SM8250 e `libqti-perfd-client.so`, fechada | Já existe algo menor: o grupo `power-hints` | Rejeitado |
| Vibração | `FF_PERIODIC`, `FF_CUSTOM` e `FF_GAIN`. O driver do r8q só tem `FF_RUMBLE` | Mudar o driver para um efeito que o motor não faz | Rejeitado |
| USB | `usb_data_enabled`, `dynamic_disable` e `port0-partner`. Diz que troca de papel, e o `max77705_usbc.c` não troca | Pequeno, só para informar o que está ligado. Veja abaixo | Adiado |
| Wi-Fi (`qcwcn`) | Os comandos nl80211 da Qualcomm. O ath11k não registra nenhum | Reescrever o HAL | Rejeitado |

Uma correção isolada da CLO também precisa de um defeito aqui para corrigir. Procurei nos três lugares mais prováveis:

- **Formato de vídeo.** O minigbm e o iris alinham NV12 e P010 do mesmo jeito. Não há o que corrigir.
- **Erro no áudio.** O HAL ativo já trata underrun, retomada e nova tentativa.
- **Bloqueio de USB.** Aqui havia um defeito. A correção usa `usbcore.authorized_default`, que já existe no 7.4. O código não é da CLO, e o primeiro passo da trilha é este.

O segundo passo seria o HAL de USB dizer o que está conectado. O driver precisa registrar o parceiro em `max77705_usbc_attach_work`, e o HAL precisa ler `/sys/class/typec/port0/data_role` e `power_role`. Reverter é tirar um patch de cada projeto. Só vale começar depois do primeiro boot.

## Tela e GPU

- `external/mesa` é o que entra na imagem. `external/mesa3d`, do AOSP, fica na árvore por causa de outros produtos.
- O composer procura a placa que tem a tela, em vez de contar com `/dev/dri/card1`. Se ele subir antes de o driver registrar a tela, a composição falha. Confira:

```bash
adb shell 'ls -l /dev/dri; dumpsys SurfaceFlinger --display-id'
```

- O firmware `a650_zap` só carrega com `r8q_zap_dyn=1`. No endereço padrão, o TrustZone da Samsung reinicia o aparelho.
- O nome da GPU precisa citar FD650. SwiftShader e llvmpipe são software, e servem só para saber que o resto funciona.

```bash
adb shell 'dumpsys SurfaceFlinger | grep GLES'
```

- A troca entre 60 e 120 Hz sem piscar depende do painel em modo comando. Teste também com a tela girando e ao retomar.

## Áudio

- O alto-falante toca pelo firmware da Samsung que o protege, com a calibração de fábrica deste aparelho. O autor das árvores relata até 95 °C na bobina com música no máximo, em um S20 FE.
- Sem esse firmware o alto-falante fica **mudo**, não desprotegido. O dmesg deve mostrar o arquivo carregado nos dois amplificadores, `11-0040` e `11-0041`:

```bash
adb shell 'dmesg | grep -E "cs35l41|q6routing"'
```

- `No speaker calibration` nessa saída é defeito: o serviço que lê a `sec_efs` não rodou. O firmware passa a medir 150 °C e abaixa o som.
- O SoundBooster aumenta o som baixo e só vale no alto-falante. Para comparar em uma build `userdebug`, com root, escreva 0 e depois 1:

```bash
adb shell 'echo 0 > /sys/module/q6routing/parameters/soundbooster'
```

- As ligações não têm cancelamento de eco nem de ruído. Teste com o viva-voz e peça para a outra pessoa dizer se ouve a própria voz.
- O HAL antigo do LineageOS carrega `audio.primary.kona.so`, de 32 bits. Aqui não há processo de 32 bits, então ele nem carrega.
- Conte os underruns antes e depois de dez minutos com a tela apagada:

```bash
adb shell 'dumpsys media.audio_flinger | grep -i underrun'
```

## Câmera e vídeo

- São quatro lentes: IMX555 na principal, HI847, S5K3L6 e IMX616 na frontal. O dmesg diz o que respondeu. Só anuncie resolução, HDR e FPS depois de abrir o arquivo gravado.
- O ISP roda na GPU, e a câmera segura a frequência mínima dela por `/sys/class/devfreq/3d00000.gpu`. Confira se o valor volta ao fechar a câmera.
- O iris decodifica H.264, HEVC e VP9 de 8 bits e grava H.264. Vídeo de 10 bits falha no driver, por isso o HAL não o anuncia e o Android usa o decodificador de software.
- O HAL de vídeo pede os próprios buffers mínimos. O Android 17 parou de somar os do display, e o efeito no iris não foi medido.
- Repita foto e vídeo depois de suspender:

```bash
adb shell 'dmesg | grep -iE "camss|csid|iris|sys error"'
```

## Energia e temperatura

- `libpm` usa `thermal-sm8250.json`: aviso severo em 90 °C e desligamento em 110 °C na CPU. Ela esfria pela frequência da CPU e da GPU. A bateria aparece, mas sem limite próprio: quem corta a carga é o kernel.
- Compare as zonas com o que o kernel mostra. Um sensor com valor impossível é defeito:

```bash
adb shell 'dumpsys thermalservice; for z in /sys/class/thermal/thermal_zone*; do echo "$(cat $z/type) $(cat $z/temp)"; done'
```

- A tela de bateria não conta o Wi-Fi, porque sem HAL ninguém mede a atividade dele. Também não há medidor de energia, então `dumpsys powerstats` não tem canais.
- O perfil do `power-hints` só usa `/dev/cpuctl/top-app/cpu.uclamp.min`, que existe em todo Android. Ele não toca em nada que precise ser observado no aparelho antes.

## Modem

- O SDX55M é um chip separado, ligado por PCIe. O `sdx55_sahara` manda o firmware das partições do próprio aparelho, e o ModemManager fala com ele.
- `qrtr-cfg 1` roda antes dos serviços, e o `rmtfs`, que serve o modem embutido no SM8250, é parado. Se ele voltar em loop, é defeito.
- `sdx55_sahara` roda como root. É o único processo que grava nas cópias da EFS do modem. Tirar as permissões que ele não usa é um bom próximo passo.
- Ordem de teste: o chip aparece, sinal, SMS, dados, ligação, os dois chips, VoLTE, modo avião e suspensão.

```bash
adb shell 'getprop | grep -E "init.svc.vendor.(sdx55|modem|radio|rmtfs)|gsm.sim.state"; dmesg | grep -iE "mhi|sahara"'
```

## Wi-Fi, Bluetooth e USB

O port não tem HAL de Wi-Fi. O Android usa a `wlan0` direto pelo `wpa_supplicant` e pelo `hostapd`. Conexão, hotspot e Wi-Fi Direct funcionam assim no código, com estes limites:

- Conexão e hotspot não ficam ligados juntos. O hotspot toma a interface e a devolve no fim.
- O telefone mostra o MAC de fábrica em toda rede, porque quem troca é o HAL.
- Hotspot só de 5 GHz é recusado. Em automático ou 2,4 GHz ele liga.
- Não há filtro de pacotes com a tela apagada, o que gasta mais bateria em rede movimentada.
- O país da rede vem do firmware, pela busca. O Android acha que o escolheu. Na userdebug, `iw reg get` mostra o que vale. Se faltarem redes dos canais 12 e 13 ou de 5 GHz, comece por aqui.

A candidata é o HAL do próprio port, `com.android.hardware.wifi.mainline`, em `hardware/mainline/common/interfaces/wifi/mainline`. Traz MAC aleatório, hotspot de 5 GHz e conexão junto com hotspot, e perde o Wi-Fi Direct. O autor só relata teste em ath10k. Se ele não subir no r8q, o Wi-Fi não liga, por isso fica fora até haver um aparelho para testar. Para experimentar em uma build de laboratório, no `device.mk` do r8q:

```make
PRODUCT_PACKAGES += com.android.hardware.wifi.mainline
```

E no `BoardConfig.mk`:

```make
WIFI_HAL_INTERFACE_COMBINATIONS := {{{STA}, 1}, {{AP}, 1}}
```

O bloqueio de USB vale para o que for ligado depois dele. O que já estava conectado continua.

## Sensores, NFC e GNSS

- O registro do SLPI é preparado antes de `qcom_q6v5_pas`, e o HAL espera até 30 segundos por ele. A proximidade vem do touch e fica pronta antes.
- Há dois controladores NFC, conforme a placa. O dmesg deve ter um `No … controller` para o que falta. Os dois ausentes é defeito.
- O GNSS sai do modem. Sem modem não há posição.

```bash
adb shell 'dumpsys sensorservice | head -40; ls -l /dev/nxp-nci /dev/s3fwrn5-nci; dmesg | grep -i "controller at"'
```

## Digital, senha e chaves

**Senha e chaves ficam em software.** O Gatekeeper e o KeyMint são os do AOSP, sem TrustZone. Não há StrongBox, atestado de hardware nem proteção contra trocar a imagem do sistema. Somado aos dados sem criptografia, um aparelho perdido expõe tudo. Veja [recovery.md](recovery.md#o-que-você-pode-perder).

A digital usa a biblioteca da Samsung e o TrustZone. O que a série mudou:

- Os erros são contados por usuário e bloqueiam em 5 e em 20 tentativas. Trocar de usuário não zera mais.
- Só um token válido e recente da senha encerra o bloqueio.
- O serviço não usa mais uma sessão liberada, o que podia derrubá-lo.

O que continua assim:

- O autor relata queda dentro da biblioteca da Samsung. O serviço não volta sozinho: a digital fica fora até reiniciar.
- Não sei se o TrustZone da Samsung também conta tentativas.
- O serviço avisa que o dedo confere mesmo quando não consegue assinar o token. A tela destrava, mas aplicativo que pede a chave recusa.

As quatro bibliotecas fechadas pedem 277 símbolos do Android 17, e todos têm dono. Isso não garante o comportamento. Se cair, o `Abort message` do tombstone separa as hipóteses:

| Mensagem | O que indica |
| --- | --- |
| `incStrong() called on` ou `incWeak called on`, com `too many times` | Uso errado do `RefBase`, que virou erro fatal depois do Android 13. É a hipótese principal |
| `Scudo ERROR:` | Memória corrompida pela biblioteca ou pelo serviço |
| Nenhuma | O endereço e a pilha dizem. Peça os símbolos da build |

Colete com `tools/collect_logs.py` e leia antes de enviar. O tombstone pode ter dados do cadastro na memória. A luz do sensor vem de `local_hbm_mode`, no painel: se o dedo acende a tela e nada acontece, confira se o nó muda de valor.

## O que não está coberto

- O Soong inteiro não rodou aqui. Nome repetido e dependência ausente aparecem em `tools/build_rom.sh <pasta> product`.
- Não abri a biblioteca `libcrypto-v33` que as bibliotecas da digital usam.
- Widevine, certificação, integridade de plataforma e aplicativo de banco não foram testados. Não conte com eles.
