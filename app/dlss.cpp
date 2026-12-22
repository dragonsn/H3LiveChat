// Private bridge for the disposable Python worker. One device and fixed
// geometry per process. A Vulkan failure terminates only this worker.
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <vector>
#include <vulkan/vulkan.h>
#include <windows.h>

#include "nvsdk_ngx_vk.h"
#include "nvsdk_ngx_helpers.h"
#include "nvsdk_ngx_helpers_vk.h"

static std::function<int(const void *, void *, int)> process;

#define NG(x)                                                                  \
  do {                                                                         \
    auto r = (x);                                                              \
    if (NVSDK_NGX_FAILED(r))                                                   \
      return 1;                                                                \
  } while (0)
#define VK(x)                                                                  \
  do {                                                                         \
    auto rc = (x);                                                             \
    if (rc) {                                                                  \
      printf(#x " %d\n", rc);                                                  \
      exit(3);                                                                 \
    }                                                                          \
  } while (0)
int setup(unsigned w, unsigned h, VkPhysicalDevice pd, VkDevice dev,
          NVSDK_NGX_Parameter *p) {
  const unsigned W = w * 2, H = h * 2;
  VkQueue q;
  vkGetDeviceQueue(dev, 0, 0, &q);
  VkCommandPoolCreateInfo pci = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
  pci.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
  VkCommandPool pool;
  VK(vkCreateCommandPool(dev, &pci, nullptr, &pool));
  VkCommandBufferAllocateInfo ca = {
      VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO};
  ca.commandPool = pool;
  ca.commandBufferCount = 1;
  VkCommandBuffer cmd;
  VK(vkAllocateCommandBuffers(dev, &ca, &cmd));
  auto begin = [=]() {
    VK(vkResetCommandBuffer(cmd, 0));
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    VK(vkBeginCommandBuffer(cmd, &bi));
  };
  auto submit = [=]() {
    VK(vkEndCommandBuffer(cmd));
    VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO};
    si.commandBufferCount = 1;
    si.pCommandBuffers = &cmd;
    VK(vkQueueSubmit(q, 1, &si, VK_NULL_HANDLE));
    VK(vkQueueWaitIdle(q));
  };
  VkPhysicalDeviceMemoryProperties mem;
  vkGetPhysicalDeviceMemoryProperties(pd, &mem);
  std::vector<VkDeviceMemory> memory;
  auto alloc = [&](VkMemoryRequirements req, VkMemoryPropertyFlags flags) {
    VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    ai.allocationSize = req.size;
    for (unsigned j = 0; j < mem.memoryTypeCount; j++)
      if ((req.memoryTypeBits & (1 << j)) &&
          (mem.memoryTypes[j].propertyFlags & flags) == flags) {
        ai.memoryTypeIndex = j;
        VkDeviceMemory m;
        VK(vkAllocateMemory(dev, &ai, nullptr, &m));
        memory.push_back(m);
        return m;
      }
    exit(5);
  };
  VkBuffer staging;
  VkBufferCreateInfo bc = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
  bc.size = W * H * 4;
  bc.usage =
      VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT;
  VK(vkCreateBuffer(dev, &bc, nullptr, &staging));
  VkMemoryRequirements req;
  vkGetBufferMemoryRequirements(dev, staging, &req);
  auto host = alloc(req, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT |
                             VK_MEMORY_PROPERTY_HOST_COHERENT_BIT |
                             VK_MEMORY_PROPERTY_HOST_CACHED_BIT);
  VK(vkBindBufferMemory(dev, staging, host, 0));
  void *ptr;
  VK(vkMapMemory(dev, host, 0, bc.size, 0, &ptr));
  VkImageSubresourceRange range = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
  begin();
  auto tex = [&](unsigned x, unsigned y, VkFormat fmt, bool output = false) {
    VkImageCreateInfo ic = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ic.imageType = VK_IMAGE_TYPE_2D;
    ic.extent = {x, y, 1};
    ic.arrayLayers = ic.mipLevels = 1;
    ic.format = fmt;
    ic.samples = VK_SAMPLE_COUNT_1_BIT;
    ic.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT |
               VK_IMAGE_USAGE_TRANSFER_SRC_BIT | VK_IMAGE_USAGE_SAMPLED_BIT |
               (output ? VK_IMAGE_USAGE_STORAGE_BIT : 0);
    VkImage im;
    VK(vkCreateImage(dev, &ic, nullptr, &im));
    vkGetImageMemoryRequirements(dev, im, &req);
    VK(vkBindImageMemory(dev, im,
                         alloc(req, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT), 0));
    VkImageViewCreateInfo vc = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO};
    vc.image = im;
    vc.viewType = VK_IMAGE_VIEW_TYPE_2D;
    vc.format = fmt;
    vc.subresourceRange = range;
    VkImageView view;
    VK(vkCreateImageView(dev, &vc, nullptr, &view));
    VkImageMemoryBarrier b = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER};
    b.image = im;
    b.subresourceRange = range;
    b.newLayout = VK_IMAGE_LAYOUT_GENERAL;
    b.dstAccessMask = VK_ACCESS_MEMORY_WRITE_BIT | VK_ACCESS_MEMORY_READ_BIT;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,
                         VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 0, nullptr, 0,
                         nullptr, 1, &b);
    return NVSDK_NGX_Create_ImageView_Resource_VK(view, im, range, fmt, x, y,
                                                  output);
  };
  auto in = tex(w, h, VK_FORMAT_R8G8B8A8_UNORM),
       out = tex(W, H, VK_FORMAT_R8G8B8A8_UNORM, true);
  auto depth = tex(w, h, VK_FORMAT_R32_SFLOAT),
       motion = tex(w, h, VK_FORMAT_R16G16_SFLOAT);
  VkClearColorValue val = {};
  vkCmdClearColorImage(cmd, motion.Resource.ImageViewInfo.Image,
                       VK_IMAGE_LAYOUT_GENERAL, &val, 1, &range);
  val.float32[0] = .5f;
  vkCmdClearColorImage(cmd, depth.Resource.ImageViewInfo.Image,
                       VK_IMAGE_LAYOUT_GENERAL, &val, 1, &range);
  auto mode = NVSDK_NGX_PerfQuality_Value_MaxPerf;
  unsigned ow, oh, x, y, a, b;
  float sharp;
  NG(NGX_DLSS_GET_OPTIMAL_SETTINGS(p, W, H, mode, &ow, &oh, &x, &y, &a, &b,
                                   &sharp));
  printf("optimal %ux%u min %ux%u max %ux%u\n", ow, oh, a, b, x, y);
  NVSDK_NGX_DLSS_Create_Params create = {};
  create.Feature.InWidth = w;
  create.Feature.InHeight = h;
  create.Feature.InTargetWidth = W;
  create.Feature.InTargetHeight = H;
  create.Feature.InPerfQualityValue = mode;
  create.InFeatureCreateFlags = NVSDK_NGX_DLSS_Feature_Flags_MVLowRes |
                                NVSDK_NGX_DLSS_Feature_Flags_AutoExposure;
  NVSDK_NGX_Handle *model = nullptr;
  NG(NGX_VULKAN_CREATE_DLSS_EXT1(dev, cmd, 1, 1, &model, p, &create));
  submit();
  NVSDK_NGX_VK_DLSS_Eval_Params e = {};
  e.Feature.pInColor = &in;
  e.Feature.pInOutput = &out;
  e.pInDepth = &depth;
  e.pInMotionVectors = &motion;
  e.InMVScaleX = e.InMVScaleY = 1;
  e.InRenderSubrectDimensions = {w, h};
  VkBufferImageCopy copy = {};
  copy.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
  auto barrier = [=]() {
    VkMemoryBarrier mb = {VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    mb.srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT | VK_ACCESS_MEMORY_READ_BIT;
    mb.dstAccessMask = mb.srcAccessMask;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT,
                         VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, 0, 1, &mb, 0,
                         nullptr, 0, nullptr);
  };

  // The Python worker owns one Vulkan device and model for its lifetime.
  process = [=](const void *src, void *dst, int reset) mutable -> int {
    memcpy(ptr, src, w * h * 4);
    begin();
    copy.imageExtent = {w, h, 1};
    vkCmdCopyBufferToImage(cmd, staging, in.Resource.ImageViewInfo.Image,
                           VK_IMAGE_LAYOUT_GENERAL, 1, &copy);
    barrier();
    e.Feature.pInColor = &in;
    e.Feature.pInOutput = &out;
    e.pInDepth = &depth;
    e.pInMotionVectors = &motion;
    e.InReset = reset;
    NG(NGX_VULKAN_EVALUATE_DLSS_EXT(cmd, model, p, &e));
    barrier();
    copy.imageExtent = {W, H, 1};
    vkCmdCopyImageToBuffer(cmd, out.Resource.ImageViewInfo.Image,
                           VK_IMAGE_LAYOUT_GENERAL, staging, 1, &copy);
    VkMemoryBarrier readback = {VK_STRUCTURE_TYPE_MEMORY_BARRIER};
    readback.srcAccessMask = VK_ACCESS_TRANSFER_WRITE_BIT;
    readback.dstAccessMask = VK_ACCESS_HOST_READ_BIT;
    vkCmdPipelineBarrier(cmd, VK_PIPELINE_STAGE_TRANSFER_BIT,
                         VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &readback, 0,
                         nullptr, 0, nullptr);
    submit();
    memcpy(dst, ptr, W * H * 4);
    return 0;
  };
  return 0;
}

extern "C" __declspec(dllexport) int init_dlss(unsigned w, unsigned h) {
  if (process || !w || !h || w > 4096 || h > 4096)
    return 9;
  VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO};
  app.apiVersion = VK_API_VERSION_1_3;
  app.pApplicationName = "H3LiveChat";
  VkInstanceCreateInfo ci = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
  ci.pApplicationInfo = &app;
  const char **ext = nullptr;
  const char **names = nullptr;
  unsigned n = 0;
  NG(NVSDK_NGX_VULKAN_RequiredExtensions(&ci.enabledExtensionCount, &ext, &n,
                                         &names));
  ci.ppEnabledExtensionNames = ext;
  VkInstance inst;
  VK(vkCreateInstance(&ci, nullptr, &inst));
  VkPhysicalDevice pd[16];
  uint32_t count = 16;
  VK(vkEnumeratePhysicalDevices(inst, &count, pd));
  for (unsigned i = 0; i < count; i++) {
    VkPhysicalDeviceProperties props;
    vkGetPhysicalDeviceProperties(pd[i], &props);
    printf("GPU %s\n", props.deviceName);
    if (props.vendorID != 0x10de)
      continue;
    VkDeviceQueueCreateInfo q = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    float one = 1;
    q.queueCount = 1;
    q.pQueuePriorities = &one;
    VkDeviceCreateInfo dc = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    dc.queueCreateInfoCount = 1;
    dc.pQueueCreateInfos = &q;
    dc.enabledExtensionCount = n;
    dc.ppEnabledExtensionNames = names;
    VkDevice dev;
    VkPhysicalDeviceFeatures features;
    vkGetPhysicalDeviceFeatures(pd[i], &features);
    dc.pEnabledFeatures = &features;
    VK(vkCreateDevice(pd[i], &dc, nullptr, &dev));
    wchar_t cwd[1024];
    auto length = GetCurrentDirectoryW(1024, cwd);
    if (!length || length >= 1024)
      return 10;
    NVSDK_NGX_FeatureCommonInfo info = {};
    const wchar_t *paths[] = {cwd};
    info.PathListInfo = {paths, 1};
    info.LoggingInfo.MinimumLoggingLevel = NVSDK_NGX_LOGGING_LEVEL_ON;
    info.LoggingInfo.LoggingCallback = [](const char *, NVSDK_NGX_Logging_Level,
                                          NVSDK_NGX_Feature) {};
    NG(NVSDK_NGX_VULKAN_Init_with_ProjectID(
        "678dc899-83b0-4257-9599-036adc70a6b3", NVSDK_NGX_ENGINE_TYPE_CUSTOM,
        "1.0", cwd, inst, pd[i], dev, vkGetInstanceProcAddr,
        vkGetDeviceProcAddr, &info));
    NVSDK_NGX_Parameter *p = nullptr;
    NG(NVSDK_NGX_VULKAN_GetCapabilityParameters(&p));
    int avail = 0;
    NG(p->Get(NVSDK_NGX_Parameter_SuperSampling_Available, &avail));
    printf("avail %d\n", avail);
    if (!avail)
      return 7;
    return setup(w, h, pd[i], dev, p);
  }
  return 8;
}
extern "C" __declspec(dllexport) int upscale_frame(const void *src, void *dst,
                                                   int reset) {
  return process(src, dst, reset);
}
