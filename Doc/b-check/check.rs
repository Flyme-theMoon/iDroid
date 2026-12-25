// SPDX-License-Identifier: GPL-3.0-or-later
use metal2vulkan_runtime::{Device, Instance};
use reims_vgpu_vulkan::{
    core::platform::os::vm::{HostAddr, HostVm},
    os::{GuestRamFile, OsVm, dma_buf_of_host, lease_guest_memory},
};
use std::{
    os::fd::{FromRawFd, OwnedFd},
    ptr::NonNull,
    sync::Arc,
};
fn main() {
    let len = 1u64 << 20;
    let fd = unsafe {
        libc::syscall(
            libc::SYS_memfd_create,
            c"checkB".as_ptr(),
            libc::MFD_CLOEXEC,
        ) as i32
    };
    assert!(fd >= 0);
    assert_eq!(unsafe { libc::ftruncate(fd, len as i64) }, 0);
    let addr = unsafe {
        libc::mmap(
            std::ptr::null_mut(),
            len as usize,
            libc::PROT_READ | libc::PROT_WRITE,
            libc::MAP_SHARED | libc::MAP_NORESERVE,
            fd,
            0,
        )
    };
    assert_ne!(addr, libc::MAP_FAILED);
    let ptr = NonNull::new(addr.cast::<u8>()).unwrap();
    let vm = OsVm::new();
    let test = |label: &str| {
        let dst = vm.allocate_anywhere(len).unwrap();
        let got = vm.remap_runs_shared_overwrite(dst, &[(HostAddr::from_ptr(addr), len)]);
        println!("{label} view = {got:?}");
        if got.is_ok() {
            unsafe {
                ptr.as_ptr().write_volatile(37);
                assert_eq!(dst.as_ptr::<u8>().read_volatile(), 37);
            }
            println!("alias read OK");
        }
        vm.deallocate(dst, len);
        println!(
            "{label} dma_buf = {:?}",
            dma_buf_of_host(ptr, len, &[(0, len)]).map(|_| ())
        );
    };
    test("no-file");
    let _lease = lease_guest_memory([GuestRamFile {
        host: addr.addr() as u64,
        guest: 1 << 32,
        length: len,
        file: Arc::new(unsafe { OwnedFd::from_raw_fd(fd) }),
        offset: 0,
    }]);
    test("with-file");
    let instance = Instance::new(&[]).unwrap();
    let phys = instance.physical_devices().unwrap().remove(0);
    let list = unsafe {
        instance
            .raw()
            .1
            .enumerate_device_extension_properties(phys.raw())
    }
    .unwrap();
    for ext in [
        c"VK_EXT_external_memory_host",
        c"VK_EXT_external_memory_dma_buf",
        c"VK_EXT_image_drm_format_modifier",
    ] {
        println!(
            "{ext:?} = {}",
            list.iter()
                .any(|e| e.extension_name_as_c_str().unwrap() == ext)
        );
    }
    let dev = Device::new(&phys, Default::default()).unwrap();
    println!(
        "import_host_memory = {:?}",
        unsafe { dev.import_host_memory(ptr, len, None) }.map(|(_, ty)| ty)
    );
    use metal2vulkan_runtime::{DispatchType, MemoryClass};
    let q = dev.new_command_queue(2).unwrap();
    let target = dev.take_block(MemoryClass::Shared, 4096).unwrap();
    let buf = dev.new_buffer(target.id, 0, 4096, None).unwrap();
    let heap = dev.take_block(MemoryClass::Shared, len).unwrap();
    println!("test heap bytes = {}", heap.len);
    for tag in ["warmup", "baseline", "read", "use_heap", "repeat"] {
        let a = dev.counters().metrics();
        let cb = q.command_buffer().unwrap();
        let mut blit = cb.blit_command_encoder().unwrap();
        blit.fill_buffer(&buf, 0..4096, 17).unwrap();
        blit.end_encoding();
        if tag == "use_heap" {
            let mut enc = cb.compute_command_encoder(DispatchType::Serial).unwrap();
            enc.use_heap(heap.id).unwrap();
            enc.end_encoding();
        } else if tag == "read" {
            cb.declare_read_block(heap.id).unwrap();
        }
        cb.commit().unwrap();
        cb.wait_until_completed().unwrap();
        let b = dev.counters().metrics();
        println!(
            "{tag} flush={} reach={} retire={} event={} staging={} invalidate={} failed={}",
            b.shared_flushed_bytes - a.shared_flushed_bytes,
            b.shared_reach_flushed_bytes - a.shared_reach_flushed_bytes,
            b.shared_retire_flushed_bytes - a.shared_retire_flushed_bytes,
            b.shared_event_flushed_bytes - a.shared_event_flushed_bytes,
            b.shared_staging_flushed_bytes - a.shared_staging_flushed_bytes,
            b.shared_invalidated_bytes - a.shared_invalidated_bytes,
            b.shared_coherence_failures - a.shared_coherence_failures
        );
    }
}
